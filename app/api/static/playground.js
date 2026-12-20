/* Session BFF only: no Bearer token, dynamic HTML or provider URLs. */
(() => {
  'use strict';
  const root = document.getElementById('pg-app');
  if (!root) return;
  const english = document.documentElement.lang === 'en';
  const stateEn = new Map([
    ['queued','Queued'],['submitting','Submitting'],['processing','Processing'],
    ['completed','Completed'],['failed','Failed'],['cancelled','Cancelled'],['timeout','Timed out'],
  ]);
  const el = id => document.getElementById(`pg-${id}`);
  const csrf = document.querySelector('meta[name="playground-csrf"]').content;
  const selectedModel = root.dataset.model || '';
  const operationKey = selectedModel ? `playground-operation:${selectedModel}` : 'playground-operation';
  const resultKey = selectedModel ? `playground-result:${selectedModel}` : 'playground-result';
  let revision = 0, pendingUploads = 0, references = new Map();
  let models = [], quote = null, sent = null, timer = null;
  // Only opaque operation IDs survive reload; prompts and responses are never stored.
  const storage = {
    get(key) { try { return sessionStorage.getItem(key); } catch (_) { return null; } },
    set(key, value) { try { sessionStorage.setItem(key, value); } catch (_) { /* memory still works */ } },
    remove(key) { try { sessionStorage.removeItem(key); } catch (_) { /* optional */ } }
  };
  let idem = storage.get(operationKey) || crypto.randomUUID();
  storage.set(operationKey, idem);
  const status = text => { el('status').textContent = text; };
  const json = value => JSON.stringify(value, null, 2);
  const option = (value, text) => {
    const node = document.createElement('option'); node.value = value; node.textContent = text; return node;
  };
  async function api(path, payload) {
    const file = payload instanceof File;
    const response = await fetch(`/cabinet/playground/${path}`, {
      credentials: 'same-origin', cache: 'no-store',
      ...(payload ? {method: 'POST', headers: {'Content-Type': file ? 'application/octet-stream' : 'application/json', 'X-CSRF-Token': csrf},
        body: file ? payload : JSON.stringify(payload)} : {})
    });
    const data = await response.json();
    if (!response.ok) {
      const code = typeof data.detail === 'string' ? data.detail : data.error?.type || `HTTP ${response.status}`;
      const error = new Error(code);
      error.requestId = data.request_id; error.status = response.status;
      throw error;
    }
    return {data, requestId: response.headers.get('X-Request-Id')};
  }

  function field(name, label, values, value, bounds) {
    const wrapper = document.createElement('label'); wrapper.textContent = label;
    const input = document.createElement(values ? 'select' : 'input');
    input.dataset.parameter = name;
    if (values) values.forEach(v => input.append(option(v, v || 'По умолчанию')));
    else if (bounds) {
      input.type = 'number';
      input.min = bounds.min ?? 1;
      input.max = bounds.max;
    }
    input.value = value; wrapper.append(input); el('fields').append(wrapper);
  }

  const definitions = {
    images: ['Изображения', 'image', '.png,.jpg,.jpeg,.webp'],
    reference_images: ['Изображения', 'image', '.png,.jpg,.jpeg,.webp'],
    reference_videos: ['Видео', 'video', '.mp4'],
    reference_audios: ['Аудио', 'audio', '.mp3,.wav'],
    start_image: ['Начальный кадр', 'image', '.png,.jpg,.jpeg,.webp'],
    end_image: ['Конечный кадр', 'image', '.png,.jpg,.jpeg,.webp']
  };

  function updateReferenceControls(controls) {
    const has = key => Boolean(references.get(key)?.length);
    const frames = has('start_image');
    const refs = ['reference_images', 'reference_videos', 'reference_audios'].some(has);
    const ratio = el('fields').querySelector('[data-parameter=aspect_ratio]');
    if (controls.frame_aspect_ratios && ratio) {
      const current = ratio.value;
      const values = frames ? controls.frame_aspect_ratios :
        refs ? controls.reference_aspect_ratios : controls.aspect_ratios;
      ratio.replaceChildren(...['', ...values].map(v => option(v, v || 'По умолчанию')));
      ratio.value = values.includes(current) ? current : '';
    }
    for (const group of el('references').children) {
      const key = group.dataset.reference;
      const entries = references.get(key) || [];
      const conflicting = key === 'end_image' ? !frames :
        key === 'start_image' ? refs : key.startsWith('reference_') && frames;
      group.hidden = conflicting;
      const full = entries.length >= controls.references[key] ||
        (key.startsWith('reference_') && [...references].filter(([k]) => k.startsWith('reference_'))
          .reduce((sum, [, items]) => sum + items.length, 0) >= controls.reference_total);
      group.querySelectorAll('input, button[data-add]').forEach(node => {
        node.disabled = full || Boolean(pendingUploads) || Boolean(sent);
      });
    }
  }

  function referenceGroup(key, limit, controls) {
    const [label, kind, accept] = definitions[key];
    const group = document.createElement('fieldset');
    group.dataset.reference = key;
    const title = document.createElement('legend'); title.textContent = label + ' · до ' + limit;
    const list = document.createElement('ul');
    const linkLabel = document.createElement('label'); linkLabel.textContent = 'HTTPS-ссылка';
    const link = document.createElement('input'); link.type = 'url'; link.maxLength = 8192; linkLabel.append(link);
    const add = document.createElement('button'); add.type = 'button'; add.dataset.add = '';
    add.textContent = 'Добавить ссылку';
    const fileLabel = document.createElement('label'); fileLabel.textContent = 'Загрузить файл (до 10 МБ)';
    const file = document.createElement('input'); file.type = 'file'; file.accept = accept; file.multiple = limit > 1; fileLabel.append(file);
    const entries = [];
    references.set(key, entries);
    function changed() {
      list.replaceChildren(...entries.map(entry => {
        const row = document.createElement('li');
        row.textContent = entry.label + ' ';
        const remove = document.createElement('button');
        remove.type = 'button'; remove.textContent = 'Удалить';
        remove.onclick = () => {
          if (sent || pendingUploads) return;
          entries.splice(entries.indexOf(entry), 1);
          if (key === 'start_image') {
            references.get('end_image')?.splice(0);
            el('references').querySelector('[data-reference=end_image] ul')?.replaceChildren();
          }
          changed();
        };
        row.append(remove); return row;
      }));
      updateReferenceControls(controls); invalidate(); display();
    }
    add.onclick = () => {
      if (sent || pendingUploads || add.disabled) return;
      try {
        const url = new URL(link.value.trim());
        if (url.protocol !== 'https:' || url.username || url.password || url.hash) throw new Error();
        entries.push({url: url.href, label: url.hostname + url.pathname});
        link.value = ''; changed();
      } catch (_) { status('Введите корректную HTTPS-ссылку на файл.'); }
    };
    file.onchange = async () => {
      const selected = [...file.files];
      if (!selected.length || pendingUploads || sent) return;
      file.value = '';
      const total = [...references].filter(([k]) => k.startsWith('reference_'))
        .reduce((sum, [, items]) => sum + items.length, 0);
      const remaining = Math.min(limit - entries.length,
        key.startsWith('reference_') ? (controls.reference_total ?? Infinity) - total : Infinity);
      if (selected.length > remaining) { status('Можно добавить ещё ' + remaining + ' файлов.'); return; }
      if (selected.some(item => item.size > 10 * 1024 * 1024)) {
        status('Один из файлов превышает 10 МБ.'); return;
      }
      pendingUploads++; invalidate(); updateReferenceControls(controls);
      status('Загружаем референс…');
      try {
        for (const item of selected) {
          if (!group.isConnected) break;
          const {data} = await api('uploads', item);
          if (!data.content_type.startsWith(kind + '/')) throw new Error('формат не подходит для этого поля');
          if (group.isConnected) {
            entries.push({url: data.url, label: item.name, uploaded: true});
            changed();
          }
        }
        if (group.isConnected) status('Референсы загружены: ' + selected.length + '.');
      } catch (error) { status('Загрузка не удалась: ' + error.message); }
      finally {
        pendingUploads--;
        const model = models.find(m => m.id === el('model').value);
        if (model) updateReferenceControls(model.controls);
      }
    };
    group.append(title, linkLabel, add, fileLabel, list); el('references').append(group);
  }

  const autoImageProtocol = 'images/auto';
  const supportsAutoImage = model => model.category === 'image' && model.controls.references?.images > 0 &&
    model.protocols.includes('images/generations') && model.protocols.includes('images/edits');
  const protocolLabel = method => method === autoImageProtocol ? 'Автоматически — по референсам' :
    method === 'images/generations' ? 'Генерация без фото' :
    method === 'images/edits' ? 'Редактирование по фото' : '/v1/' + method;

  function parameters() {
    const model = models.find(m => m.id === el('model').value);
    el('fields').replaceChildren(); el('references').replaceChildren(); references = new Map();
    if (!model) return;
    const controls = model.controls;
    const protocol = el('protocol').value;
    if (model.category === 'chat') {
      const name = protocol === 'responses' ? 'max_output_tokens' : protocol === 'gemini/generateContent' ? 'maxOutputTokens' : 'max_tokens';
      field(name, 'Максимум токенов ответа', null, Math.min(1024, controls.max_tokens), {max: controls.max_tokens});
    } else {
      if (controls.resolutions) field('resolution', 'Разрешение', controls.resolutions, controls.default_resolution);
      if (controls.duration) field('duration', 'Длительность, сек.', null, 5, controls.duration);
      if (controls.n) field('n', 'Количество изображений', null, 1, controls.n);
      if (controls.aspect_ratios) field('aspect_ratio', 'Соотношение сторон', ['', ...controls.aspect_ratios],
        controls.default_aspect_ratio || '');
      if (controls.frame === 'size') field('size', 'Размер (auto или ширина×высота через x)', null, 'auto');
      if (controls.quality) field('quality', 'Качество', controls.quality, controls.default_quality);
      if (controls.response_formats) field('response_format', 'Формат ответа', controls.response_formats, 'b64_json');
      if (protocol === autoImageProtocol || protocol === 'images/edits' || model.category === 'video') {
        for (const [key, limit] of Object.entries(controls.references)) referenceGroup(key, limit, controls);
        updateReferenceControls(controls);
      }
    }
    invalidate(); display();
  }
  function chooseModel() {
    const model = models.find(m => m.id === el('model').value);
    el('protocol').replaceChildren();
    if (supportsAutoImage(model)) el('protocol').append(option(autoImageProtocol, protocolLabel(autoImageProtocol)));
    model.protocols.forEach(p => el('protocol').append(option(p, protocolLabel(p))));
    el('protocol').value = supportsAutoImage(model) ? autoImageProtocol : model.default_protocol;
    parameters();
  }
  function payload() {
    const chosen = el('protocol').value;
    const protocol = chosen === autoImageProtocol ?
      (references.get('images')?.length ? 'images/edits' : 'images/generations') : chosen;
    const prompt = el('prompt').value;
    let body = protocol === 'responses' ? {input: prompt} :
      ['messages', 'chat/completions'].includes(protocol) ? {messages: [{role: 'user', content: prompt}]} : {prompt};
    el('fields').querySelectorAll('[data-parameter]').forEach(input => {
      if (input.value !== '') body[input.dataset.parameter] = input.type === 'number' ? Number(input.value) : input.value;
    });

    for (const [key, entries] of references) {
      if (!entries.length) continue;
      if (key === 'images') body.images = entries.map(({url}) => ({image_url: url}));
      else if (key === 'start_image' || key === 'end_image') body[key] = {url: entries[0].url};
      else body[key] = entries.map(({url}) => ({url}));
    }
    if (protocol === 'gemini/generateContent') {
      body = {contents: [{role: 'user', parts: [{text: prompt}]}],
        generationConfig: {maxOutputTokens: body.maxOutputTokens || 1024}};
    }
    body.model = el('model').value;
    body.stream = false;
    // Some image contracts reject controls outside their allowlist.
    if (!['responses', 'messages', 'chat/completions'].includes(protocol)) delete body.stream;
    return {protocol, api_key_id: el('key').value, body, idempotency_key: idem};
  }
  function display() {
    try {
      const value = sent || payload();
      el('effective-method').textContent = 'Метод запроса: /v1/' + value.protocol;
      const safe = JSON.parse(JSON.stringify(value.body), (_, v) =>
        typeof v === 'string' && v.includes('/media/playground/') ? '<временный файл>' : v);
      el('request').textContent = json(safe);
      if ([...references.values()].flat().some(entry => entry.uploaded)) {
        el('curl').textContent = 'Для curl замените загруженный референс собственной HTTPS-ссылкой.';
        return;
      }
      // Shell single-quote escaping preserves arbitrary prompt text, including $() and backticks.
      const quoted = "'" + JSON.stringify(value.body).replace(/'/g, "'\\''") + "'";
      el('curl').textContent = `curl '${location.origin}/v1/${value.protocol}' \\\n  -H "Authorization: Bearer $NEIRONYCH_API_KEY" \\\n  -H 'Content-Type: application/json' \\\n  -H 'Idempotency-Key: playground:${idem}' \\\n  --data-raw ${quoted}`;
    } catch (_) { el('request').textContent = 'Проверьте параметры запроса.'; }
  }
  function invalidate() {
    revision++; quote = null; el('run').disabled = true;
    el('estimate').textContent = 'Рассчитайте стоимость перед отправкой.';
  }
  function freeze(value) {
    el('form').querySelectorAll('input, select, textarea, #pg-references button').forEach(node => { node.disabled = value; });
  }
  async function calculate() {
    if (pendingUploads || !el('form').reportValidity()) return;
    const currentRevision = revision;
    el('quote').disabled = true; el('run').disabled = true;
    try {
      const value = sent || payload();
      const calculated = (await api('quote', value)).data;
      if (currentRevision !== revision || pendingUploads) return;
      quote = calculated;
      el('estimate').textContent = `Оценка: ${quote.estimate_rub} ₽. ${quote.notice} ` +
        'Для текста и видео это предварительный резервный расчёт, а не фиксированная цена.';
      el('run').disabled = false; status('Стоимость рассчитана. Подтвердите платный запрос кнопкой отправки.');
    } catch (error) { quote = null; status(`Расчёт недоступен: ${error.message}`); }
    finally { el('quote').disabled = false; }
  }
  function preview(data) {
    el('preview').replaceChildren();
    const video = data.video?.url;
    const items = video ? [{url: video, video: true}] : (Array.isArray(data.data) ? data.data.slice(0, 4) : []);
    items.forEach(item => {
      let url = null;
      if (item.url) {
        try { const parsed = new URL(item.url, location.origin);
          if (parsed.origin === location.origin && !parsed.username && !parsed.password) url = parsed.href;
        } catch (_) { /* untrusted URL */ }
      } else if (item.b64_json && /^[A-Za-z0-9+/=\r\n]+$/.test(item.b64_json)) {
        url = `data:image/png;base64,${item.b64_json}`;
      }
      if (!url) return;
      const media = document.createElement(item.video ? 'video' : 'img');
      media.src = url; media.setAttribute('referrerpolicy', 'no-referrer');
      if (item.video) { media.controls = true; media.preload = 'metadata'; } else media.alt = english ? 'Generation result' : 'Результат генерации';
      el('preview').append(media);
      if (!url.startsWith('data:')) {
        const link = document.createElement('a'); link.href = url; link.textContent = english ? 'Open result ↗' : 'Открыть результат ↗';
        link.target = '_blank'; link.rel = 'noopener noreferrer'; link.referrerPolicy = 'no-referrer';
        el('preview').append(link);
      }
    });
  }
  async function poll(id) {
    clearTimeout(timer);
    try {
      const {data} = await api(`results/${encodeURIComponent(id)}`);
      el('result-status').textContent = `${english ? stateEn.get(data.status) || data.status : data.status} · ${id}` +
        (data.charge_rub !== null
          ? ` · ${english ? 'Charged' : 'Списано'} ${data.charge_rub} ₽`
          : english ? ' · Charge pending' : ' · Списание уточняется');
      el('response').textContent = json(data); preview(data.response || {});
      if (!['completed', 'failed', 'cancelled', 'timeout'].includes(data.status)) {
        timer = setTimeout(() => poll(id), 3000);
      }
    } catch (error) {
      const retry = ![401, 403, 404].includes(error.status);
      if (english) {
        el('result-status').textContent = retry ? 'Result unavailable. Retrying.' : 'Result unavailable.';
      } else {
        status(`Статус недоступен: ${error.message}. Проверим повторно.`);
      }
      if (retry) timer = setTimeout(() => poll(id), 10000);
    }
  }
  el('form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!quote || el('run').disabled) return;
    el('run').disabled = true; el('quote').disabled = true; el('new').disabled = true;
    sent = sent || payload(); freeze(true); display(); status('Выполняется платный запрос…');
    try {
      const {data, requestId} = await api('run', {...sent, quote_token: quote.quote_token});
      el('response').textContent = json(data); preview(data);
      const id = requestId || data.request_id || data.id;
      if (id) { storage.set(resultKey, id); await poll(id); }
      status('Запрос принят. Статус и фактические расходы отображаются справа.');
    } catch (error) {
      if (error.requestId) { storage.set(resultKey, error.requestId); await poll(error.requestId); }
      status(`Ответ не получен: ${error.message}. Рассчитайте стоимость и повторите тот же запрос; ` +
        'idempotency key сохранён. Не создавайте новую генерацию для проверки статуса.');
    } finally { quote = null; el('quote').disabled = false; el('new').disabled = false; }
  });
  el('quote').addEventListener('click', calculate);
  el('new').addEventListener('click', () => {
    sent = null; idem = crypto.randomUUID(); storage.set(operationKey, idem);
    storage.remove(resultKey); clearTimeout(timer); freeze(false); parameters(); el('quote').disabled = false;
    el('preview').replaceChildren(); el('response').textContent = '';
    el('result-status').textContent = english ? 'No request submitted yet.' : 'Запрос ещё не отправлен.';
    if (!selectedModel) history.replaceState(null, '', '/cabinet?section=playground');
    status('Новый запрос подготовлен. Отправка создаст отдельную платную генерацию.');
  });
  el('model').addEventListener('change', chooseModel);
  el('protocol').addEventListener('change', parameters);
  el('form').addEventListener('input', () => { if (!sent) { invalidate(); display(); } });
  (async () => {
    try {
      const {data} = await api('catalog');
      models = selectedModel ? data.models.filter(m => m.id === selectedModel) : data.models;
      if (!models.length || !data.keys.length) {
        status(!models.length ? 'Эта модель недоступна вашему аккаунту.' : 'Создайте активный API-ключ в разделе «API-ключи».'); return;
      }
      models.forEach(m => el('model').append(option(m.id, m.name)));
      data.keys.forEach(k => el('key').append(option(k.id, k.name)));
      chooseModel(); root.hidden = false; status('Выберите модель и задайте параметры.');
      const queryId = new URLSearchParams(location.search).get('generation_id');
      const resultId = queryId && /^[0-9a-f-]{36}$/.test(queryId) ? queryId : storage.get(resultKey);
      if (resultId) { freeze(true); el('quote').disabled = true;
        el('request').textContent = english ? 'Original request JSON is not stored in the browser. Result opened from history.'
          : 'Исходный JSON не сохраняется в браузере. Открыт результат из истории.';
        el('curl').textContent = ''; await poll(resultId);
        status(english ? 'Opened from request history. Select New request to start another generation.'
          : 'Восстановлен статус последнего запроса. Для новой генерации нажмите «Новый запрос».'); }
    } catch (error) { status(`Не удалось загрузить песочницу: ${error.message}. Обновите страницу.`); }
  })();
  window.addEventListener('pagehide', () => clearTimeout(timer));
})();

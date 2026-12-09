/* Keep the landing page independent of the catalog; unobtrusively fill in current public rates. */
(() => {
  const target = document.querySelector('#nano3-launch-prices');
  if (!target) return;

  const ru = document.documentElement.lang === 'ru';
  const tiers = ['1K', '2K', '4K'];
  fetch('/api/v1/catalog/pricing', { credentials: 'omit', cache: 'no-store' })
    .then((response) => response.ok ? response.json() : null)
    .then((items) => {
      if (!Array.isArray(items)) return;
      const rates = new Map();
      for (const item of items) {
        if (item?.model_slug !== 'nano-banana-3' || item.mode !== 'default' ||
            item.billing_unit !== 'generation' || !tiers.includes(item.resolution)) continue;
        if (rates.has(item.resolution) || typeof item.price_rub !== 'string' ||
            !/^\d+\.\d{2}$/.test(item.price_rub) || /^0+\.00$/.test(item.price_rub)) return;
        rates.set(item.resolution, item.price_rub);
      }
      if (!tiers.every((tier) => rates.has(tier))) return;
      const groups = rates.get('1K') === rates.get('2K')
        ? [['1K / 2K', rates.get('1K')], ['4K', rates.get('4K')]]
        : tiers.map((tier) => [tier, rates.get(tier)]);
      const prices = groups.map(([tier, rate]) => `${tier}: ${ru ? rate.replace('.', ',') : rate} ₽`);
      target.textContent = prices.join(' · ') + (ru ? ' за изображение' : ' per image');
      target.hidden = false;
    })
    .catch(() => { /* The same-origin model page remains available as the price link. */ });
})();

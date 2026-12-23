"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowDownToLine, ArrowUpRight, Plus, Trash2 } from "lucide-react";
import RevealText from "./RevealText";

type Controls = {
  max_tokens?: number; resolutions?: string[]; default_resolution?: string;
  duration?: {min:number;max:number}; n?: {max:number};
  aspect_ratios?: string[]; default_aspect_ratio?: string; reference_aspect_ratios?: string[];
  frame_aspect_ratios?: string[]; frame?: string; quality?: string[]; default_quality?: string;
  response_formats?: string[]; output_formats?: string[]; custom_size?: {min_pixels:number;max_pixels:number;max_aspect_ratio:number}; references?: Record<string,number>; reference_total?: number;
};
type Model = {id:string;name:string;category:string;protocols:string[];default_protocol:string;controls:Controls};
type Catalog = {models:Model[];keys:{id:string;name:string}[]};
type Field = {id:string;label:string;value:string;options?:string[];customSize?:boolean;bounds?:{min?:number;max:number}};
type Reference = {url:string;label:string;uploaded?:boolean};
type References = Record<string,Reference[]>;
type Payload = {protocol:string;api_key_id:string;body:Record<string,unknown>;idempotency_key:string};
type Quote = {estimate_rub:string|number;quote_token:string;expires_at:number;notice:string};
type ApiResult = {data:Record<string,unknown>;requestId:string|null};
type Props = {csrf:string;selectedModel:string;initialGeneration:string;scope:string;english?:boolean};
const fieldStyle="mt-2 min-h-11 w-full min-w-0 border border-cult-border bg-cult-black px-3 py-2 text-sm text-cult-text";
const labelStyle="block min-w-0 text-xs text-cult-muted";
const btn="inline-flex min-h-11 items-center justify-center gap-2 rounded-full border border-cult-border px-4 py-2 text-sm hover:border-acid hover:text-acid disabled:opacity-40";
const primary="inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-acid px-4 py-2 text-sm font-bold text-cult-black disabled:opacity-40";
const refsMeta:Record<string,[string,string,string]>={
  images:["Изображения","image",".png,.jpg,.jpeg,.webp"],
  reference_images:["Изображения","image",".png,.jpg,.jpeg,.webp"],
  reference_videos:["Видео","video",".mp4"],
  reference_audios:["Аудио","audio",".mp3,.wav"],
  start_image:["Начальный кадр","image",".png,.jpg,.jpeg,.webp"],
  end_image:["Конечный кадр","image",".png,.jpg,.jpeg,.webp"],
};
const autoImageProtocol="images/auto";
function supportsAutoImage(model:Model){
  return model.category==="image"&&(model.controls.references?.images??0)>0&&
    model.protocols.includes("images/generations")&&model.protocols.includes("images/edits");
}
function protocolLabel(method:string, english = false){
  return method===autoImageProtocol?playgroundLabel("Автоматически — по референсам", english):method==="images/generations"?
    playgroundLabel("Генерация без фото", english):method==="images/edits"?playgroundLabel("Редактирование по фото", english):"/v1/"+method;
}
const textProtocols=["responses","messages","chat/completions"];
const terminal=["completed","failed","cancelled","timeout"];
const store={
  get(key:string){try{return sessionStorage.getItem(key);}catch{return null;}},
  set(key:string,value:string){try{sessionStorage.setItem(key,value);}catch{/* memory still works */}},
  remove(key:string){try{sessionStorage.removeItem(key);}catch{/* optional */}},
};
const asRecord=(value:unknown):Record<string,unknown>=>value&&typeof value==="object"&&!Array.isArray(value)?value as Record<string,unknown>:{};
const asString=(value:unknown)=>typeof value==="string"?value:"";
const json=(value:unknown)=>JSON.stringify(value,null,2);
class ApiError extends Error {
  constructor(message:string,readonly status:number,readonly requestId:string){super(message);}
}
async function api(csrf:string,path:string,payload?:object|File,signal?:AbortSignal):Promise<ApiResult>{
  const file=payload instanceof File;
  const response=await fetch("/cabinet/playground/"+path,{
    credentials:"same-origin",cache:"no-store",signal,
    ...(payload?{method:"POST",headers:{"Content-Type":file?"application/octet-stream":"application/json","X-CSRF-Token":csrf},
      body:file?payload:JSON.stringify(payload)}:{}),
  });
  const data=asRecord(await response.json().catch(()=>({})));
  if(!response.ok)throw new ApiError(asString(data.detail)||asString(asRecord(data.error).type)||"HTTP "+response.status,response.status,asString(data.request_id));
  return {data,requestId:response.headers.get("X-Request-Id")};
}
function parameters(model:Model,protocol:string):Field[]{
  const c=model.controls, fields:Field[]=[];
  if(model.category==="chat"){
    const max=c.max_tokens??1024;
    return [{id:protocol==="responses"?"max_output_tokens":protocol==="gemini/generateContent"?"maxOutputTokens":"max_tokens",label:"Максимум токенов ответа",value:String(Math.min(1024,max)),bounds:{min:1,max}}];
  }
  if(c.resolutions?.length)fields.push({id:"resolution",label:"Разрешение",options:c.resolutions,value:c.default_resolution&&c.resolutions.includes(c.default_resolution)?c.default_resolution:c.resolutions[0]});
  if(c.duration)fields.push({id:"duration",label:"Длительность, сек.",value:String(Math.max(c.duration.min,Math.min(5,c.duration.max))),bounds:c.duration});
  if(c.n)fields.push({id:"n",label:"Количество изображений",value:"1",bounds:{min:1,max:c.n.max}});
  if(c.aspect_ratios)fields.push({id:"aspect_ratio",label:"Соотношение сторон",options:["",...c.aspect_ratios],value:c.default_aspect_ratio||""});
  if(c.frame==="size")fields.push({id:"size",label:"Размер (auto или ширина×высота через x)",value:"auto"});
  if(c.custom_size)fields.push({id:"size",label:"Свой размер (ШxВ, заменяет пресеты)",value:"",customSize:true});
  if(c.output_formats)fields.push({id:"output_format",label:"Формат файла",options:c.output_formats,value:c.output_formats[0]});
  if(c.quality)fields.push({id:"quality",label:"Качество",options:c.quality,value:c.default_quality||c.quality[0]||""});
  if(c.response_formats)fields.push({id:"response_format",label:"Формат ответа",options:c.response_formats,value:c.response_formats.includes("b64_json")?"b64_json":c.response_formats[0]||""});
  return fields;
}
function adjustRatio(fields:Field[],controls:Controls,references:References){
  if(!controls.frame_aspect_ratios)return fields;
  const has=(key:string)=>!!references[key]?.length;
  const ratios=has("start_image")?controls.frame_aspect_ratios:["reference_images","reference_videos","reference_audios"].some(has)?controls.reference_aspect_ratios:controls.aspect_ratios;
  return fields.map(field=>field.id==="aspect_ratio"?{...field,options:["",...(ratios||[])],value:ratios?.includes(field.value)?field.value:""}:field);
}
function payload(protocol:string,model:string,key:string,prompt:string,fields:Field[],references:References,idem:string):Payload{
  if(protocol===autoImageProtocol)protocol=references.images?.length?"images/edits":"images/generations";
  const body:Record<string,unknown>=protocol==="responses"?{input:prompt}:["messages","chat/completions"].includes(protocol)?{messages:[{role:"user",content:prompt}]}:{prompt};
  for(const field of fields)if(field.value!=="")body[field.id]=field.bounds?Number(field.value):field.value;
  if(body.size && body.size!=="auto" && fields.some(field=>field.id==="size" && field.customSize)){delete body.resolution;delete body.aspect_ratio;}
  for(const [name,entries] of Object.entries(references)){
    if(!entries.length)continue;
    if(name==="images")body.images=entries.map(({url})=>({image_url:url}));
    else if(name==="start_image"||name==="end_image")body[name]={url:entries[0].url};
    else body[name]=entries.map(({url})=>({url}));
  }
  if(protocol==="gemini/generateContent"){
    body.contents=[{role:"user",parts:[{text:prompt}]}];
    body.generationConfig={maxOutputTokens:body.maxOutputTokens||1024};
    delete body.prompt;delete body.maxOutputTokens;
  }
  body.model=model;
  if(textProtocols.includes(protocol))body.stream=false;
  return {protocol,api_key_id:key,body,idempotency_key:idem};
}
function previewItems(value:unknown){
  const data=asRecord(value),video=asString(asRecord(data.video).url);
  const items=video?[{url:video,video:true}]:Array.isArray(data.data)?data.data.slice(0,4):[];
  return items.flatMap((raw:unknown)=>{
    const item=asRecord(raw);let url="";
    const src=asString(item.url),base64=asString(item.b64_json);
    if(src){try{const parsed=new URL(src,location.origin);if(parsed.origin===location.origin&&!parsed.username&&!parsed.password)url=parsed.href;}catch{/* untrusted URL */}}
    else if(base64&&/^[A-Za-z0-9+/=\r\n]+$/.test(base64))url="data:image/png;base64,"+base64;
    return url?[{url,video:item.video===true}]:[];
  });
}
const playgroundEn = new Map<string,string>([
  ["Изображения","Images"],
  ["Видео","Video"],
  ["Аудио","Audio"],
  ["Начальный кадр","First frame"],
  ["Конечный кадр","Last frame"],
  ["Автоматически — по референсам","Automatic — based on references"],
  ["Генерация без фото","Generate without an image"],
  ["Редактирование по фото","Edit an image"],
  ["Максимум токенов ответа","Maximum output tokens"],
  ["Разрешение","Resolution"],
  ["Длительность, сек.","Duration, seconds"],
  ["Количество изображений","Number of images"],
  ["Соотношение сторон","Aspect ratio"],
  ["Размер (auto или ширина×высота через x)","Size (auto or width x height)"],
  ["Качество","Quality"],
  ["Свой размер (ШxВ, заменяет пресеты)","Custom size (WxH, overrides presets)"],
  ["Формат файла","File format"],
  ["Формат ответа","Response format"],
  ["HTTPS-ссылка","HTTPS URL"],
  ["Добавить ссылку","Add URL"],
  ["Загрузить файл (до 10 МБ)","Upload a file (up to 10 MB)"],
  ["Загружаем доступные модели…","Loading available models…"],
  ["Предыдущий запрос мог быть принят. Проверьте историю запросов перед новой генерацией.","The previous request may have been accepted. Check request history before starting another generation."],
  ["Эта модель недоступна вашему аккаунту.","This model is unavailable for your account."],
  ["Создайте активный API-ключ в разделе «API-ключи».","Create an active key in API keys."],
  ["Выберите модель и задайте параметры.","Select a model and set its parameters."],
  ["Референс добавлен.","Reference added."],
  ["Введите корректную HTTPS-ссылку на файл.","Enter a valid HTTPS URL for the file."],
  ["Один из файлов превышает 10 МБ.","One of the files exceeds 10 MB."],
  ["Загружаем референс…","Uploading reference…"],
  ["Рассчитываем стоимость…","Calculating estimate…"],
  ["Стоимость рассчитана. Подтвердите платный запрос кнопкой отправки.","Estimate ready. Select Send paid request to confirm."],
  ["Выполняется платный запрос…","Submitting paid request…"],
  ["Запрос принят. Статус и фактические расходы отображаются в результате.","Request accepted. See its status and actual charges under Result."],
  ["Новый запрос получит отдельный idempotency key. Если предыдущий запрос ещё выполняется, проверьте его статус в истории. Продолжить?","A new request uses a separate idempotency key. If the previous request is still running, check its status in history. Continue?"],
  ["Новый запрос подготовлен. Отправка создаст отдельную платную генерацию.","New request ready. Submitting will start a separate paid generation."],
  ["<временный файл>","<temporary file>"],
  ["Для curl замените загруженный референс собственной HTTPS-ссылкой.","For curl, replace the uploaded reference with your own HTTPS URL."],
  ["Песочница API","API Playground"],
  ["Реальные запросы с текущего баланса. Перед отправкой необходимо рассчитать стоимость.","Requests use your current balance. Calculate an estimate before submitting."],
  ["Повторить загрузку","Retry loading"],
  ["Создать API-ключ","Create an API key"],
  ["Запрос","Request"],
  ["Модель","Model"],
  ["API-ключ (только название)","API key (name only)"],
  ["Метод API","API method"],
  ["Без фото — генерация, с фото — редактирование. Метод запроса: /v1/","Without an image: generate. With an image: edit. API method: /v1/"],
  ["Задание","Prompt"],
  ["Опишите задачу","Describe what to generate"],
  ["По умолчанию","Default"],
  ["Рассчитайте стоимость перед отправкой.","Calculate an estimate before submitting."],
  ["Рассчитать стоимость","Calculate estimate"],
  ["Отправить платный запрос","Send paid request"],
  ["Новый запрос","New request"],
  ["Повтор отправки использует тот же idempotency key. Для новой генерации нажмите «Новый запрос». Стоимость для текста и видео — предварительная оценка, итоговое списание по фактическому usage API.","Retrying uses the same idempotency key. Select New request for a separate generation. Text and video prices are estimates; your final charge reflects actual API usage."],
]);
function playgroundLabel(ru: string, english: boolean) {
  return english ? playgroundEn.get(ru) ?? ru : ru;
}
function ReferenceGroup({name,limit,items,addDisabled,locked,add,upload,remove,english}:{english:boolean;name:string;limit:number;items:Reference[];addDisabled:boolean;locked:boolean;add:(url:string)=>boolean;upload:(files:File[])=>void;remove:(index:number)=>void}){
  const [link,setLink]=useState("");
  const [label,,accept]=refsMeta[name];
  return <fieldset className="min-w-0 space-y-3 rounded-xl border border-cult-border p-3 sm:p-4">
    <legend className="px-1 text-sm font-medium">{playgroundLabel(label,english)} · {english?"up to":"до"} {limit}</legend>
    {items.map((item,index)=><div key={index} className="flex items-center justify-between gap-2 border-b border-cult-border pb-2"><span className="min-w-0 break-all text-xs text-cult-muted">{item.label}</span><button type="button" className={btn} disabled={locked} onClick={()=>remove(index)} aria-label={(english?"Remove ":"Удалить ")+item.label}><Trash2 size={15}/></button></div>)}
    <label className={labelStyle}>{playgroundLabel("HTTPS-ссылка",english)}<input type="url" maxLength={8192} className={fieldStyle} value={link} disabled={addDisabled} onChange={event=>setLink(event.target.value)}/></label>
    <button className={btn} type="button" disabled={addDisabled||!link.trim()} onClick={()=>{if(add(link))setLink("");}}>{playgroundLabel("Добавить ссылку",english)}</button>
    <label className={labelStyle}>{playgroundLabel("Загрузить файл (до 10 МБ)",english)}<input type="file" accept={accept} multiple={limit>1} className={fieldStyle} disabled={addDisabled} onChange={event=>{const files=Array.from(event.target.files||[]);event.target.value="";if(files.length)upload(files);}}/></label>
  </fieldset>;
}
function Output({label,value}:{label:string;value:string}){
  return <section><h3 className="mb-2 text-sm font-medium">{label}</h3><pre tabIndex={0} data-native-cursor data-lenis-prevent className="min-h-16 max-h-80 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-cult-border bg-cult-black p-3 text-xs text-cult-muted">{value||"—"}</pre></section>;
}
const resultStates = new Map([
  ["queued","Queued"],["submitting","Submitting"],["processing","Processing"],
  ["completed","Completed"],["failed","Failed"],["cancelled","Cancelled"],["timeout","Timed out"],
]);

export default function PlaygroundView({csrf,selectedModel,initialGeneration,scope,english=false}:Props){
  const noResult = english ? "No request submitted yet." : "Запрос ещё не отправлен.";
  const [catalog,setCatalog]=useState<Catalog|null>(null);
  const [modelId,setModelId]=useState("");
  const [keyId,setKeyId]=useState("");
  const [protocol,setProtocol]=useState("");
  const [prompt,setPrompt]=useState("");
  const [fields,setFields]=useState<Field[]>([]);
  const [references,setReferences]=useState<References>({});
  const [idem,setIdem]=useState("");
  const [quote,setQuote]=useState<{value:Quote;request:Payload}|null>(null);
  const [sent,setSent]=useState<Payload|null>(null);
  const [busy,setBusy]=useState("");
  const [restored,setRestored]=useState(false);
  const [resultId,setResultId]=useState("");
  const [resultStatus,setResultStatus]=useState(noResult);
  const [response,setResponse]=useState<Record<string,unknown>|null>(null);
  const [preview,setPreview]=useState<Record<string,unknown>|null>(null);
  const [status,setStatus]=useState(playgroundLabel("Загружаем доступные модели…",english));
  const [loadError,setLoadError]=useState(false);
  const gate=useRef(false),form=useRef<HTMLFormElement>(null);
  const storagePrefix="playground:"+scope+":"+(selectedModel||"all");
  const operationKey=storagePrefix+":operation",resultKey=storagePrefix+":result",pendingKey=storagePrefix+":pending";
  const model=catalog?.models.find(item=>item.id===modelId);
  const locked=!!sent||restored, disabled=locked||!!busy;
  const invalidate=()=>setQuote(null);
  function chooseModel(next:Model){
    const method=supportsAutoImage(next)?autoImageProtocol:next.protocols.includes(next.default_protocol)?next.default_protocol:next.protocols[0]||"";
    setModelId(next.id);setProtocol(method);setFields(parameters(next,method));setReferences({});invalidate();
  }
  useEffect(()=>{
    const controller=new AbortController();
    const operation=store.get(operationKey)||crypto.randomUUID();
    setIdem(operation);store.set(operationKey,operation);
    const validId=/^[0-9a-f-]{36}$/i.test(initialGeneration)?initialGeneration:store.get(resultKey)||"";
    if(validId){setResultId(validId);setRestored(true);}
    else if(store.get(pendingKey)){setRestored(true);setStatus(playgroundLabel("Предыдущий запрос мог быть принят. Проверьте историю запросов перед новой генерацией.",english));}
    void (async()=>{
      try{
        const {data}=await api(csrf,"catalog",undefined,controller.signal);
        if(controller.signal.aborted)return;
        if(!Array.isArray(data.models)||!Array.isArray(data.keys))throw Error("Некорректный ответ каталога");
        const loaded=data as unknown as Catalog;
        const models=selectedModel?loaded.models.filter(item=>item.id===selectedModel):loaded.models;
        setCatalog({...loaded,models});
        if(models.length)chooseModel(models[0]);
        if(loaded.keys.length)setKeyId(loaded.keys[0].id);
        if(validId)setStatus(english?"Restored request status.":"Восстановлен статус последнего запроса.");
        else if(!store.get(pendingKey))setStatus(!models.length?playgroundLabel("Эта модель недоступна вашему аккаунту.",english):!loaded.keys.length?playgroundLabel("Создайте активный API-ключ в разделе «API-ключи».",english):playgroundLabel("Выберите модель и задайте параметры.",english));
      }catch(error){if(!controller.signal.aborted){setLoadError(true);setStatus(english?"Could not load the Playground. Try again.":"Не удалось загрузить песочницу: "+(error instanceof Error?error.message:"ошибка"));}}
    })();
    return()=>controller.abort();
  },[csrf,selectedModel,initialGeneration,operationKey,resultKey,pendingKey,english]);
  useEffect(()=>{
    if(!resultId)return;
    const controller=new AbortController();let timer:ReturnType<typeof setTimeout>;
    async function poll(){
      try{
        const {data}=await api(csrf,"results/"+encodeURIComponent(resultId),undefined,controller.signal);
        if(controller.signal.aborted)return;
        const state=asString(data.status);
        const translatedState=english?(resultStates.get(state)??state):state;
        setResultStatus(translatedState+" · "+resultId+(data.charge_rub!=null
          ? (english?" · Charged ":" · Списано ")+String(data.charge_rub)+" ₽"
          : english?" · Charge pending":" · Списание уточняется"));
        setResponse(data);setPreview(asRecord(data.response));
        if(!terminal.includes(state))timer=setTimeout(()=>void poll(),3000);
        else store.remove(pendingKey);
      }catch(error){
        if(controller.signal.aborted)return;
        setResultStatus(english?"Result unavailable. Check request history.":"Статус недоступен. Проверьте историю запросов.");
        if(!(error instanceof ApiError)||![401,403,404].includes(error.status))timer=setTimeout(()=>void poll(),10000);
      }
    }
    void poll();
    return()=>{controller.abort();clearTimeout(timer);};
  },[csrf,resultId,pendingKey,english]);
  useEffect(()=>{
    if(!quote)return;
    const timer=setTimeout(()=>setQuote(current=>current===quote?null:current),Math.max(0,quote.value.expires_at*1000-Date.now()));
    return()=>clearTimeout(timer);
  },[quote]);
  function begin(message:string){
    if(gate.current)return false;
    gate.current=true;setBusy(message);return true;
  }
  function finish(){gate.current=false;setBusy("");}
  function updateRefs(next:References){
    setReferences(next);
    if(model)setFields(current=>adjustRatio(current,model.controls,next));
    invalidate();
  }
  function allowed(name:string){
    if(!model||disabled||gate.current)return false;
    const c=model.controls,has=(key:string)=>!!references[key]?.length;
    const frames=has("start_image"),refs=["reference_images","reference_videos","reference_audios"].some(has);
    if(name==="end_image"&&!frames||name==="start_image"&&refs||name.startsWith("reference_")&&frames)return false;
    if((references[name]?.length||0)>=(c.references?.[name]||0))return false;
    const total=Object.entries(references).filter(([key])=>key.startsWith("reference_")).reduce((sum,[,items])=>sum+items.length,0);
    return !name.startsWith("reference_")||total<(c.reference_total??Infinity);
  }
  function add(name:string,raw:string){
    if(!allowed(name))return false;
    try{
      const url=new URL(raw.trim());
      if(url.protocol!=="https:"||url.username||url.password||url.hash||raw.length>8192)throw Error();
      updateRefs({...references,[name]:[...(references[name]||[]),{url:url.href,label:url.hostname+url.pathname}]});
      setStatus(playgroundLabel("Референс добавлен.",english));return true;
    }catch{setStatus(playgroundLabel("Введите корректную HTTPS-ссылку на файл.",english));return false;}
  }
  async function upload(name:string,files:File[]){
    if(!allowed(name)||!model)return;
    const c=model.controls,entries=[...(references[name]||[])];
    const total=Object.entries(references).filter(([key])=>key.startsWith("reference_")).reduce((sum,[,items])=>sum+items.length,0);
    const remaining=Math.min((c.references?.[name]||0)-entries.length,name.startsWith("reference_")?(c.reference_total??Infinity)-total:Infinity);
    if(files.length>remaining){setStatus(english?"More files allowed: "+remaining+".":"Можно добавить ещё "+remaining+" файлов.");return;}
    if(files.some(file=>file.size>10*1024*1024)){setStatus(playgroundLabel("Один из файлов превышает 10 МБ.",english));return;}
    if(!begin("upload"))return;
    invalidate();setStatus(playgroundLabel("Загружаем референс…",english));
    try{
      for(const file of files){
        const {data}=await api(csrf,"uploads",file);
        const url=asString(data.url),kind=asString(data.content_type);
        if(!url||!kind.startsWith(refsMeta[name][1]+"/"))throw Error("Формат не подходит для этого поля");
        entries.push({url,label:file.name,uploaded:true});
        updateRefs({...references,[name]:[...entries]});
      }
      setStatus(english?"References uploaded: "+files.length+".":"Референсы загружены: "+files.length+".");
    }catch(error){setStatus(english?"Upload failed. Check the file format and try again.":"Загрузка не удалась: "+(error instanceof Error?error.message:"ошибка"));}
    finally{finish();}
  }
  function remove(name:string,index:number){
    if(disabled||gate.current)return;
    const next={...references,[name]:(references[name]||[]).filter((_,i)=>i!==index)};
    if(name==="start_image")next.end_image=[];
    updateRefs(next);
  }
  const current=sent||payload(protocol,modelId,keyId,prompt,fields,references,idem);
  async function calculate(){
    if(restored||!idem||!model||!keyId||(!sent&&!form.current?.reportValidity())||!begin("quote"))return;
    invalidate();setStatus(playgroundLabel("Рассчитываем стоимость…",english));
    try{
      const request=current;
      const {data}=await api(csrf,"quote",request);
      const value=data as unknown as Quote;
      if(typeof value.quote_token!=="string"||!Number.isFinite(value.expires_at)||value.expires_at*1000<=Date.now())throw Error("Оценка недоступна");
      setQuote({value,request});setStatus(playgroundLabel("Стоимость рассчитана. Подтвердите платный запрос кнопкой отправки.",english));
    }catch{setStatus(english?"Could not calculate an estimate. Check request settings and try again.":"Не удалось рассчитать стоимость. Проверьте параметры запроса.");}
    finally{finish();}
  }
  async function run(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(!quote||quote.value.expires_at*1000<=Date.now()||restored||!begin("run"))return;
    const request=quote.request;
    setSent(request);invalidate();store.set(pendingKey,request.idempotency_key);setStatus(playgroundLabel("Выполняется платный запрос…",english));
    try{
      const {data,requestId}=await api(csrf,"run",{...request,quote_token:quote.value.quote_token});
      setResponse(data);setPreview(data);
      const id=requestId||asString(data.request_id)||asString(data.id);
      if(id){store.set(resultKey,id);setResultId(id);}
      setStatus(playgroundLabel("Запрос принят. Статус и фактические расходы отображаются в результате.",english));
    }catch(error){
      if(error instanceof ApiError&&error.requestId){store.set(resultKey,error.requestId);setResultId(error.requestId);}
      const status = error instanceof ApiError && !error.requestId ? error.status : 0;
      const guidance = new Map<number, [string,string]>([
        [401, ["Сессия истекла. Войдите снова и проверьте историю.", "Your session expired. Sign in again and check history."]],
        [403, ["Доступ отклонён. Проверьте права в кабинете.", "Access denied. Check your account permissions."]],
        [402, ["Недостаточно доступных средств. Проверьте баланс и цену.", "Not enough available balance. Check your balance and the estimate."]],
        [422, ["Проверьте параметры и ограничения модели.", "Check the request parameters and model limits."]],
        [429, ["Слишком много запросов. Подождите и проверьте историю.", "Too many requests. Wait and check history before trying again."]],
      ]).get(status);
      setStatus(guidance ? guidance[english ? 1 : 0] : english
        ? "Request outcome uncertain. Check history first. To retry the exact same request, get a fresh estimate; the idempotency key is preserved."
        : "Результат запроса неизвестен. Сначала проверьте историю. Для повтора того же запроса обновите расчёт; ключ идемпотентности сохранён.");
    }finally{finish();}
  }
  function reset(){
    if(gate.current)return;
    if((sent||restored)&&!window.confirm(playgroundLabel("Новый запрос получит отдельный idempotency key. Если предыдущий запрос ещё выполняется, проверьте его статус в истории. Продолжить?",english)))return;
    const next=crypto.randomUUID();setIdem(next);store.set(operationKey,next);store.remove(resultKey);store.remove(pendingKey);
    setSent(null);setRestored(false);setResultId("");setResponse(null);setPreview(null);setResultStatus(noResult);invalidate();setReferences({});
    if(model)setFields(parameters(model,protocol));
    const query=new URLSearchParams(location.search);query.delete("generation_id");history.replaceState(null,"",location.pathname+"?"+query.toString());
    setStatus(playgroundLabel("Новый запрос подготовлен. Отправка создаст отдельную платную генерацию.",english));
  }
  const safeRequest=restored?(english?"Original request JSON is not stored in the browser. Result opened from history.":"Исходный JSON не сохраняется в браузере. Открыт результат из истории."):JSON.stringify(current.body,(_,value)=>typeof value==="string"&&value.includes("/media/playground/")?playgroundLabel("<временный файл>",english):value,2);
  const shellQuoted="'"+JSON.stringify(current.body).replace(/'/g,"'\\''")+"'";
  const curl=restored?"":Object.values(references).flat().some(item=>item.uploaded||item.url.includes("/media/playground/"))?playgroundLabel("Для curl замените загруженный референс собственной HTTPS-ссылкой.",english):typeof location==="undefined"?"": ["curl '"+location.origin+"/v1/"+current.protocol+"'","  -H \"Authorization: Bearer $NEIRONYCH_API_KEY\"","  -H 'Content-Type: application/json'","  -H 'Idempotency-Key: playground:"+idem+"'","  --data-raw "+shellQuoted].join(" \\\n");
  const frames=!!references.start_image?.length,hasRefs=["reference_images","reference_videos","reference_audios"].some(key=>!!references[key]?.length);
  return <div className="space-y-5">
    <div className="mb-8 mt-10 flex flex-wrap items-end justify-between gap-4 lg:mt-14"><div><RevealText className="font-serif text-[clamp(2rem,4.2vw,4rem)] leading-[1.08] tracking-editorial">{playgroundLabel("Песочница API",english)}</RevealText><p className="mt-4 max-w-xl text-sm text-cult-muted">{playgroundLabel("Реальные запросы с текущего баланса. Перед отправкой необходимо рассчитать стоимость.",english)}</p></div><a className={btn} href={english?"/cabinet-ui/?section=logs&lang=en":"/cabinet-ui/?section=logs"}>{english?"Request history":"История и расходы"} <ArrowUpRight size={15}/></a></div>
    <p role="status" className="break-words rounded-xl border border-cult-border bg-cult-panel p-4 text-sm text-cult-muted">{status}</p>
    {loadError&&<button className={btn} onClick={()=>location.reload()}>{playgroundLabel("Повторить загрузку",english)}</button>}
    {catalog&&!catalog.keys.length&&<a className={primary} href={english?"/cabinet-ui/?section=keys&lang=en":"/cabinet-ui/?section=keys"}>{playgroundLabel("Создать API-ключ",english)}</a>}
    {catalog&&(model||restored)&&<div className="grid min-w-0 gap-5 xl:grid-cols-2">
      <section className="min-w-0 rounded-2xl border border-cult-border bg-cult-panel p-4 sm:p-6">
        <h2 className="mb-5 font-serif text-3xl">{playgroundLabel("Запрос",english)}</h2>
        <form ref={form} onSubmit={run} onInvalid={event=>{
          if (!english) return;
          const control = event.target as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
          setStatus(control.validity.valueMissing && control instanceof HTMLTextAreaElement
            ? "Enter a prompt before continuing." : "Check the highlighted field before continuing.");
        }} className="space-y-4">
          <label className={labelStyle}>{playgroundLabel("Модель",english)}<select className={fieldStyle} value={modelId} required disabled={disabled} onChange={event=>{const next=catalog.models.find(item=>item.id===event.target.value);if(next)chooseModel(next);}}>{catalog.models.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
          <label className={labelStyle}>{playgroundLabel("API-ключ (только название)",english)}<select className={fieldStyle} value={keyId} required disabled={disabled} onChange={event=>{setKeyId(event.target.value);invalidate();}}>{catalog.keys.map(key=><option key={key.id} value={key.id}>{key.name}</option>)}</select></label>
          <label className={labelStyle}>{playgroundLabel("Метод API",english)}<select className={fieldStyle} value={protocol} required disabled={disabled} onChange={event=>{setProtocol(event.target.value);if(model)setFields(parameters(model,event.target.value));setReferences({});invalidate();}}>{model&&supportsAutoImage(model)&&<option value={autoImageProtocol}>{protocolLabel(autoImageProtocol,english)}</option>}{model?.protocols.map(method=><option key={method} value={method}>{protocolLabel(method,english)}</option>)}</select></label>
          {protocol===autoImageProtocol&&<p className="text-xs text-cult-muted">{playgroundLabel("Без фото — генерация, с фото — редактирование. Метод запроса: /v1/",english)}{current.protocol}</p>}
          <label className={labelStyle}>{playgroundLabel("Задание",english)}<textarea className={fieldStyle} rows={4} value={prompt} required disabled={disabled} placeholder={playgroundLabel("Опишите задачу",english)} onChange={event=>{setPrompt(event.target.value);invalidate();}}/></label>
          <div className="grid gap-3 sm:grid-cols-2">{fields.map(field=><label key={field.id} className={labelStyle}>{playgroundLabel(field.label,english)}{field.options?<select className={fieldStyle} value={field.value} disabled={disabled} onChange={event=>{setFields(current=>current.map(item=>item.id===field.id?{...item,value:event.target.value}:item));invalidate();}}>{field.options.map(value=><option key={value} value={value}>{value||playgroundLabel("По умолчанию",english)}</option>)}</select>:<input className={fieldStyle} type={field.bounds?"number":"text"} min={field.bounds?.min??1} max={field.bounds?.max} value={field.value} disabled={disabled} onChange={event=>{setFields(current=>current.map(item=>item.id===field.id?{...item,value:event.target.value}:item));invalidate();}}/>}</label>)}</div>
          {(protocol===autoImageProtocol||protocol==="images/edits"||model?.category==="video")&&Object.entries(model?.controls.references||{}).filter(([name])=>refsMeta[name]&&!(name==="end_image"&&!frames||name==="start_image"&&hasRefs||name.startsWith("reference_")&&frames)).map(([name,limit])=><ReferenceGroup key={modelId+protocol+name} name={name} limit={limit} english={english} items={references[name]||[]} addDisabled={!allowed(name)} locked={disabled} add={raw=>add(name,raw)} upload={files=>void upload(name,files)} remove={index=>remove(name,index)}/>)}
          <p aria-live="polite" className="text-sm text-cult-muted">{quote?(english?"Estimate: ":"Оценка: ")+quote.value.estimate_rub+" ₽. "+(english?"Estimate only. Final charges are based on actual API usage.":quote.value.notice):playgroundLabel("Рассчитайте стоимость перед отправкой.",english)}</p>
          <div className="flex flex-wrap gap-2"><button type="button" className={btn} disabled={!!busy||restored||!keyId||!model||!idem} onClick={()=>void calculate()}>{playgroundLabel("Рассчитать стоимость",english)}</button><button type="submit" className={primary} disabled={!quote||!!busy||restored}>{playgroundLabel("Отправить платный запрос",english)}</button><button type="button" className={btn} disabled={!!busy} onClick={reset}><Plus size={15}/>{playgroundLabel("Новый запрос",english)}</button></div>
          <p className="text-xs leading-relaxed text-cult-muted">{playgroundLabel("Повтор отправки использует тот же idempotency key. Для новой генерации нажмите «Новый запрос». Стоимость для текста и видео — предварительная оценка, итоговое списание по фактическому usage API.",english)}</p>
        </form>
      </section>
      <section className="min-w-0 space-y-5 rounded-2xl border border-cult-border bg-cult-panel p-4 sm:p-6">
        <h2 className="font-serif text-3xl">{english?"Result":"Результат"}</h2><p role="status" className="break-all text-sm text-cult-muted">{resultStatus}</p>
        {preview&&previewItems(preview).map((item,index)=><div key={index} className="space-y-2">{item.video?<video src={item.url} controls preload="metadata" className="w-full"/>:<img src={item.url} alt={english?"Generation result":"Результат генерации"} referrerPolicy="no-referrer" className="max-h-96 w-full object-contain"/>}{!item.url.startsWith("data:")&&<a className={btn} href={item.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer"><ArrowDownToLine size={15}/>{english?"Open result":"Открыть результат"}</a>}</div>)}
        <Output label={english?"JSON request":"JSON-запрос"} value={safeRequest}/><Output label={english?"JSON response":"JSON-ответ"} value={response?json(response):""}/><p className="text-xs text-cult-muted">{english?"Set NEIRONYCH_API_KEY on your machine to run curl.":"Для curl укажите ключ в переменной NEIRONYCH_API_KEY на своей машине."}</p><Output label="curl" value={curl}/>
      </section>
    </div>}
  </div>;
}

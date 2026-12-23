export const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const path={
 sidebar:'M3 5h18v14H3zM9 5v14',book:'M12 6Q8 3 2 4v15q6-1 10 2 4-3 10-2V4q-6-1-10 2v15',
 stack:'m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',
 edit:'M14 5 4 15l-1 6 6-1L21 8a2 2 0 0 0-5-5L14 5Zm0 0 5 5M13 21h8',
 history:'M3 11a9 9 0 1 1 2 7M3 4v7h7m2-4v6l3 2',
 download:'M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5',up:'M12 16V4m-5 5 5-5 5 5M3 15v5h18v-5',
 search:'M17 10A7 7 0 1 1 3 10a7 7 0 0 1 14 0Zm-2 5 6 6',
 close:'m5 5 14 14M19 5 5 19',arrow:'M4 12h16m-7-7 7 7-7 7',
 prev:'m15 6-6 6 6 6',next:'m9 6 6 6-6 6',down:'m6 9 6 6 6-6',filter:'M3 5h18M6 12h12M9 19h6',
 note:'M4 4h16v13H9l-5 4zM8 9h8M8 13h5',save:'M4 3h13l4 4v14H3V3zM7 3v6h9V3M7 21v-8h10v8',
 flag:'M5 22V3c5-5 9 5 15 0v11c-6 5-10-5-15 0',
 external:'M14 4h6v6M20 4 10 14M10 5H4v15h15v-6',copy:'M9 8h12v13H9zM5 16H3V3h12v2',
 zoom:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 11v6m0-10v.1',
 mark:'M3 19h18M4 15l3-5L17 2l5 6-11 8H5Zm4-5 4 6',check:'m4 12 5 5L20 6',
 tick:'M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0zm4 0 3 3 5-6',
 file:'M5 2h9l5 5v15H5zM13 2v6h6M9 12h6m-6 4h5',more:'M4 12h2m5 0h2m5 0h2',
 quote:'M4 12V9q0-5 6-6M4 12h6v7H4zM14 12V9q0-5 6-6m-6 9h6v7h-6z',
 grid:'M3 4h18v16H3zM3 10h18M10 4v16'
};
export const icon=name=>Object.hasOwn(path,name)?`<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${path[name]}"/></svg>`:'';

// Inputs are normalized project objects. Never embed a local path in the browser.
export function docUrl(doc, page = 0) {
  if (!doc) return '';
  if (doc.format === 'pdf') {
    const fragment = Number.isSafeInteger(+page) && +page > 0 ? '#page=' + Number(page) : '';
    return '/pdf/' + encodeURIComponent(doc.id) + fragment;
  }
  return /^https:\/\//i.test(doc.origin || '') ? doc.origin : '';
}
export function numberLabel(doc, page) {
  const text = doc?.format === 'text';
  if (!page) return text ? '网页原文' : '完整 PDF';
  return text ? '网页第 ' + page + ' 段' : 'PDF 第 ' + page + ' 页';
}
const names = {
  expression:'表述判断', opinion:'作者意见', decision:'处理决定', zh:'中文改写', en:'英文改写',
  enRequest:'英文修改要求', origin:'表述来源', target:'终稿位置', suggestion:'协作建议',
  flag:'跟进', customSource:'补充来源', limitNote:'本句的证据边界', risk:'重要程度',
  comparison:'对应关系', compareNote:'版本比较意见', logic:'段落论证与遗漏', placement:'段落安排',
  direction:'证据方向', strength:'证据强度', read:'查阅情况', reason:'核对依据', pin:'版本与位置',
  counter:'其他解释与限制', quote:'摘录', translation:'辅助对译', model:'翻译工具', translationNote:'译文疑点',
};
export const fieldName = field => field.startsWith('mark_') ? '划注' : Object.hasOwn(names,field) ? names[field] : field;
const when = new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
export function fmtTime(value) {
  const d = new Date(value);
  return isNaN(+d) ? '' : when.format(d);
}

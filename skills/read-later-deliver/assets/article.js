// Article text on a page that can act: the library page calls the agent's server and sends it prompts, so an article must
// never become markup. Everything here builds DOM nodes; nothing is parsed as HTML. Keep it that way: no innerHTML.
//
// Used by template.html (render.py puts this file into it) and by a host agent's own page that shows the library.
//   ReadLater.article(markdown)  → DocumentFragment
//   ReadLater.webUrl(value)      → the address when it is http(s), else ''
//   ReadLater.fromSelection / locate / wrap / unwrap → highlight anchoring, see references/contract.md of read-later-ingest
const ReadLater = (() => {
  const MAX_DEPTH = 6, MAX_LABEL = 2000, MAX_URL = 4000, CTX = 32;
  let budget = 0;  // bracket-matching steps left for this article, so a page of open brackets cannot freeze the reader

  function webUrl(value){
    const s = String(value == null ? '' : value).trim();
    if (!/^https?:\/\//i.test(s)) return '';
    try { return new URL(s).href; } catch { return ''; }
  }

  function el(tag, children, cls){
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    for (const c of children || []) node.append(c);  // one by one: a spread of a very long article overflows the stack
    return node;
  }
  function link(url, children){
    const a = el('a', children); a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer';
    return a;
  }

  // The index of the bracket that closes the one at `from`, or -1.
  function closing(s, from, open, close, max){
    let depth = 0;
    for (let i = from, end = Math.min(s.length, from + max); i < end && budget > 0; i++, budget--){
      if (s[i] === '\\'){ i++; continue; }
      if (s[i] === open) depth++;
      else if (s[i] === close && --depth === 0) return i;
    }
    return -1;
  }
  // `[label](target "title")` at `at` (the opening bracket): {label, url, end}, or null.
  function reference(s, at){
    const mid = closing(s, at, '[', ']', MAX_LABEL);
    if (mid === -1 || s[mid + 1] !== '(') return null;
    const end = closing(s, mid + 1, '(', ')', MAX_URL);
    if (end === -1) return null;
    return { label: s.slice(at + 1, mid), url: s.slice(mid + 2, end).trim().split(/\s/)[0], end: end + 1 };
  }

  // Where the emphasis opened before `from` closes. A single star skips over **bold** inside it; at *** the inner one closes first.
  function star(s, from, two){
    if (two){ const end = s.indexOf('**', from); return end > from && s[end + 2] === '*' && s.slice(from, end).replaceAll('**', '').split('*').length % 2 === 0 ? end + 1 : end; }
    for (let i = from; i < s.length && budget > 0; i++, budget--){
      if (s[i] !== '*') continue;
      if (s[i + 1] !== '*' || (s[i + 2] === '*' && i > from && !/\s/.test(s[i - 1]))) return i;
      const end = s.indexOf('**', i + 2); if (end === -1) return -1;
      i = end + 1;
    }
    return -1;
  }

  // One line of text → nodes. `inLink` stops a link inside a link.
  function inline(s, depth = 0, inLink = false){
    if (depth > MAX_DEPTH) return [document.createTextNode(s)];
    const out = []; let text = '';
    const flush = () => { if (text){ out.push(document.createTextNode(text)); text = ''; } };
    const put = node => { flush(); out.push(node); };
    for (let i = 0; i < s.length;){
      const c = s[i]; let m;
      if (c === '\u0001'){ put(el('br')); i++; continue; }  // a hard line break, see article()
      if (c === '`' && (m = s.indexOf('`', i + 1)) > i + 1){ put(el('code', [s.slice(i + 1, m)])); i = m + 1; continue; }
      if (c === '!' && s[i + 1] === '[' && (m = reference(s, i + 1))){
        const src = webUrl(m.url);
        if (src){ const img = el('img'); img.alt = m.label; img.loading = 'lazy'; img.referrerPolicy = 'no-referrer'; img.src = src; put(img); }
        i = m.end; continue;
      }
      if (c === '[' && (m = reference(s, i)) && m.label){
        const url = inLink ? '' : webUrl(m.url), kids = inline(m.label, depth + 1, inLink || !!url);
        flush(); if (url) out.push(link(url, kids)); else for (const k of kids) out.push(k);
        i = m.end; continue;
      }
      if (c === '*'){
        if (s.startsWith('***', i) && (m = s.indexOf('***', i + 3)) > i + 3){ put(el('b', [el('i', inline(s.slice(i + 3, m), depth + 1, inLink))])); i = m + 3; continue; }
        let two = s[i + 1] === '*', from = i + (two ? 2 : 1), end = -1;
        if (s.startsWith('***', i) && (m = star(s, i + 1, false)) > i + 1){ two = false; from = i + 1; end = m; } else end = star(s, from, two);
        if (end > from){ put(el(two ? 'b' : 'i', inline(s.slice(from, end), depth + 1, inLink))); i = end + (two ? 2 : 1); continue; }
        if (two){ text += '**'; i += 2; continue; }
      }
      if (c === '<' && (m = /^<(br\s?\/?|\/?mark)>/i.exec(s.slice(i, i + 8)))){  // PDF extraction leftovers
        if (/^br/i.test(m[1])) put(el('br'));
        i += m[0].length; continue;
      }
      if (c === 'h' && !inLink && (i === 0 || /[\s(:\u0001]/.test(s[i - 1])) && (m = /^https?:\/\/[^\s<)\u0001]+/.exec(s.slice(i, i + MAX_URL)))){  // a bare address
        const shown = m[0].replace(/[.,;:]$/, ''), url = webUrl(shown);
        if (url){ put(link(url, [shown])); i += shown.length; continue; }
      }
      text += c; i++;
    }
    flush();
    return out;
  }

  // Minimal Markdown → DOM: headings, lists, quotes, code, tables, images, links, emphasis.
  function article(src){
    const root = document.createDocumentFragment(), lines = String(src || '').split('\n');
    let para = [], list = null, code = null;
    budget = 5e6;
    // One newline of text between blocks and around list items. It shows nowhere, but highlights are offsets into this
    // text: without it the stored ones move, and a quote across two paragraphs is not found.
    const put = node => root.append(...(root.firstChild ? ['\n', node] : [node]));
    const add = (tag, text) => put(el(tag, inline(text)));
    const pre = rows => put(el('pre', [el('code', [rows.join('\n')])]));
    const isRow = s => /^\s*\|/.test(s || ''), isSep = s => /^\s*\|?\s*:?-{3,}/.test((s || '').slice(0, 200)) && s.includes('|');
    const cells = (r, tag) => el('tr', r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => el(tag, inline(c.trim()))));
    const table = rows => put(el('div', [el('table', [el('thead', [cells(rows[0], 'th')]), el('tbody', rows.slice(2).map(r => cells(r, 'td')))])], 'tbl'));
    const flush = () => { if (para.length){ add('p', para.join(' ')); para = []; } list = null; };
    const item = (tag, text) => { if (!list || list.localName !== tag){ flush(); list = el(tag, ['\n']); put(list); } list.append(el('li', inline(text)), '\n'); };
    for (let i = 0; i < lines.length; i++){
      const raw = lines[i], l = raw.trimEnd(); let m;
      if (code){ if (/^```/.test(l)){ pre(code); code = null; } else code.push(l); continue; }
      if (/^```/.test(l)){ flush(); code = []; continue; }
      // a blank line inside a list (a "loose" list) keeps the list open, so numbering continues instead of restarting at 1
      if (!l.trim()){ if (list && (list.localName === 'ul' ? /^\s*[-*+]\s+/ : /^\s*\d+[.)]\s+/).test(lines[i + 1] || '')) continue; flush(); continue; }
      if (/^\s*<!--.*-->$/.test(l)) continue;
      if (isRow(l) && isSep(lines[i + 1])){ flush(); const rows = []; while (i < lines.length && isRow(lines[i])) rows.push(lines[i++]); i--; table(rows); continue; }
      if ((m = l.match(/^(#{1,6})\s+(.*)/))){ flush(); add('h' + Math.min(3, m[1].length), m[2]); continue; }
      if (/^(-{3,}|\*{3,})$/.test(l)){ flush(); put(el('hr')); continue; }
      if ((m = l.match(/^>\s?(.*)/))){ flush(); add('blockquote', m[1]); continue; }
      if ((m = l.match(/^\s*[-*+]\s+(.*)/))){ item('ul', m[1]); continue; }
      if ((m = l.match(/^\s*\d+[.)]\s+(.*)/))){ item('ol', m[1]); continue; }
      if (/^!\[/.test(l.trim())){ flush(); add('p', l.trim()); continue; }
      if (list) flush();
      para.push(/  $/.test(raw) ? l.trim() + '\u0001' : l.trim());  // two trailing spaces = hard break; inline() makes it <br>
    }
    flush(); if (code) pre(code);
    return root;
  }

  // --- highlight anchoring: W3C TextQuoteSelector (exact/prefix/suffix) plus offsets into the article's textContent ---
  function textNodes(root){ const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), out = []; let n; while ((n = w.nextNode())) out.push(n); return out; }
  function offsetOf(root, node, offset){ const r = document.createRange(); r.selectNodeContents(root); r.setEnd(node, offset); return r.toString().length; }
  function fromSelection(root){
    const sel = window.getSelection(); if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    const r = sel.getRangeAt(0).cloneRange(); if (!r.intersectsNode(root)) return null;
    const all = document.createRange(); all.selectNodeContents(root);  // take only what is in the article: a drag often ends beside it
    if (r.compareBoundaryPoints(Range.START_TO_START, all) < 0) r.setStart(root, 0);
    if (r.compareBoundaryPoints(Range.END_TO_END, all) > 0) r.setEnd(root, root.childNodes.length);
    const exact = r.toString(); if (!exact.trim()) return null;
    const start = offsetOf(root, r.startContainer, r.startOffset), end = start + exact.length, text = root.textContent;
    const whole = s => s.replace(/^[\udc00-\udfff]|[\ud800-\udbff]$/g, '');  // the cut can halve an emoji, and half of one cannot be saved
    return { exact, prefix: whole(text.slice(Math.max(0, start - CTX), start)), suffix: whole(text.slice(end, end + CTX)), start, end };
  }
  function locate(text, h){
    if (Number.isInteger(h.start) && text.slice(h.start, h.start + h.exact.length) === h.exact) return h.start;
    const hits = []; for (let i = text.indexOf(h.exact); i !== -1; i = text.indexOf(h.exact, i + 1)) hits.push(i);
    if (hits.length < 2) return hits.length ? hits[0] : -1;
    const score = i => { const pre = text.slice(Math.max(0, i - CTX), i), suf = text.slice(i + h.exact.length, i + h.exact.length + CTX); let sc = 0;
      for (let k = 1; k <= Math.min(pre.length, (h.prefix||'').length) && pre[pre.length-k] === h.prefix[h.prefix.length-k]; k++) sc++;
      for (let k = 0; k < Math.min(suf.length, (h.suffix||'').length) && suf[k] === h.suffix[k]; k++) sc++; return sc; };
    return hits.map(i => [score(i), i]).sort((a,b) => b[0]-a[0] || a[1]-b[1])[0][1];
  }
  // Marks add no text, so offsets into root.textContent stay valid with other highlights already in place.
  function wrap(root, start, end, mk){
    let pos = 0;
    for (let node of textNodes(root)){
      const len = node.data.length, ns = pos, ne = pos + len; pos = ne;
      if (ne <= start || ns >= end || !len) continue;
      if (start > ns) node = node.splitText(start - ns);
      if (end < ne) node.splitText(end - Math.max(start, ns));
      const m = mk(); node.parentNode.insertBefore(m, node); m.appendChild(node);
    }
  }
  function unwrap(marks){ for (const m of marks){ const parent = m.parentNode; while (m.firstChild) parent.insertBefore(m.firstChild, m); m.remove(); parent.normalize(); } }

  return { article, webUrl, fromSelection, locate, wrap, unwrap };
})();

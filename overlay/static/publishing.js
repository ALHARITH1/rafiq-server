/* صفحة «النشر»: اكتب المنشور مرة واحدة، اختر القنوات، وتابع النتيجة. إضافة فقط، لا تغيّر أي صفحة قائمة. */
(function () {
  if (typeof VIEWS === 'undefined' || typeof ADMIN_NAV === 'undefined') return;
  I18N.ar.publishing = 'النشر';
  if (I18N.en) I18N.en.publishing = 'Publishing';
  ICONS.publishing = 'M2.01 21 23 12 2.01 3 2 10l15 2-15 2z';
  ADMIN_NAV.unshift(['publishing', 'publishing']);
  // حساب مالك غير مدير: يظهر له البند إذا سمح الخادم له (يُفحص بعد تسجيل الدخول).
  (function () {
    let tries = 0;
    const probe = async () => {
      if (typeof state === 'undefined' || !state.me) return false;
      if (state.me.role === 'admin') return true;
      try {
        const r = await fetch('/api/publishing', { credentials: 'same-origin' });
        if (r.ok) { if (!NAV.some((x) => x[0] === 'publishing')) { NAV.push(['publishing', 'publishing']); render(); } return true; }
      } catch (e) { /* ignore */ }
      return false;
    };
    const t = setInterval(async () => { tries++; if (await probe() || tries > 120) clearInterval(t); }, 5000);
  })();

  const css = document.createElement('style');
  css.textContent = `
  .pub-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;align-items:start}
  @media (max-width:1000px){.pub-grid{grid-template-columns:1fr}}
  .pub-col{background:var(--surface);border:1px solid var(--line);border-radius:16px;overflow:hidden}
  .pub-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 18px;background:#0E2C45;color:#fff}
  .pub-head b{display:flex;align-items:center;gap:10px;font-size:17px}
  .pub-head b i{font-style:normal;display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;background:#E0BC62;color:#0E2C45;font-size:14px;font-weight:800}
  .pub-head span{color:#E0BC62;font-weight:700}
  .pub-body{padding:18px;display:flex;flex-direction:column;gap:12px}
  .pub-lab{font-size:13px;color:var(--muted);margin-bottom:-4px}
  .pub-hint{font-size:12px;color:var(--muted);line-height:1.7}
  .pub-ch{display:grid;grid-template-columns:auto 1fr auto;gap:10px;align-items:center;border:1px solid var(--line);border-radius:12px;padding:10px 12px;background:var(--bg)}
  .pub-ch.off{opacity:.72}
  .pub-ch input{width:18px;height:18px;margin:0}
  .pub-ch .nm{font-weight:700}
  .pub-ch .sb{font-size:12px;color:var(--muted);line-height:1.6}
  .pub-badge{font-size:12px;font-weight:700;padding:3px 10px;border-radius:999px;white-space:nowrap}
  .pub-badge.ok{background:#D9F3EC;color:#0B6B5B}.pub-badge.warn{background:#FBEBC8;color:#8A5A00}.pub-badge.off{background:#E7E9EC;color:#4B5563}.pub-badge.bad{background:#FBE0DC;color:#B3261E}
  .pub-btns{display:flex;gap:10px;flex-wrap:wrap}
  .pub-go{background:#13806F;color:#fff;border:1px solid #13806F;font-weight:700}
  .pub-out{border:1px solid #13806F;color:#13806F;background:transparent}
  .pub-gold{background:#E0BC62;color:#1E1E1E;border:1px solid #E0BC62;font-weight:700}
  .pub-res{border-top:1px solid var(--line);padding:10px 0;display:grid;grid-template-columns:1fr auto;gap:6px 10px;align-items:center}
  .pub-res:first-child{border-top:0}
  .pub-res .dt{grid-column:1/-1;font-size:12px;color:var(--muted);line-height:1.7;overflow-wrap:anywhere}
  .pub-res .ac{grid-column:1/-1;display:flex;gap:8px;flex-wrap:wrap}
  .pub-rules{border:1px solid var(--line);border-radius:12px;padding:12px 16px;font-size:13px;line-height:1.9}
  .pub-rules div{margin-bottom:6px;color:var(--muted)}
  .pub-note{margin-top:18px;border:1px solid #E0BC62;background:var(--gold-soft);color:var(--fg);border-radius:12px;padding:14px 18px;line-height:1.9;font-size:14px}
  .pub-recent{display:flex;justify-content:space-between;gap:8px;align-items:center;padding:8px 0;border-top:1px solid var(--line);cursor:pointer;font-size:13px}
  .pub-recent:first-child{border-top:0}
  .pub-file{display:flex;align-items:center;justify-content:space-between;gap:8px;border:1px dashed var(--line);border-radius:12px;padding:10px 12px;background:var(--bg)}
  `;
  document.head.append(css);

  const STATUS = {
    published: ['نُشر', 'ok'], uploaded_private: ['رُفع (خاص)', 'warn'], scheduled: ['مجدول', 'ok'],
    draft_ready: ['مسودة جاهزة', 'warn'], posted_manually: ['نُشر يدويًا', 'ok'], failed: ['فشل', 'bad'],
    blocked: ['متوقف', 'off'], running: ['جارٍ…', 'warn'], skipped: ['تخطّى', 'off'],
  };
  const RULES = [
    'لا نشر دون ضغطك على «انشر» لكل منشور.',
    'قنوات رسمية ومجانية فقط، بلا ربط غير رسمي.',
    'كل محاولة تُسجَّل هنا مع سبب أي فشل.',
    'تُضاف الصفحة دون مس خدمة العملاء أو «فوري».',
  ];
  const fmtSize = (n) => n > 1048576 ? (n / 1048576).toFixed(1) + ' م.ب' : Math.max(1, Math.round(n / 1024)) + ' ك.ب';
  const fmtTime = (s) => { try { return new Date(s).toLocaleString('ar-SA-u-ca-gregory', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }); } catch (e) { return s; } };

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* fallback */ }
    const ta = el('textarea', { style: 'position:fixed;opacity:0;top:0;left:0' }); ta.value = text;
    document.body.append(ta); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    ta.remove(); return ok;
  }

  function uploadFile(file, onProgress) {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open('POST', '/api/publishing/media?name=' + encodeURIComponent(file.name));
      x.setRequestHeader('X-Harith', '1');
      x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(Math.round(e.loaded * 100 / e.total)); };
      x.onload = () => {
        let d = {}; try { d = JSON.parse(x.responseText); } catch (e) { /* ignore */ }
        if (x.status >= 200 && x.status < 300) resolve(d); else reject(new Error(d.error || ('HTTP ' + x.status)));
      };
      x.onerror = () => reject(new Error('انقطع الاتصال أثناء الرفع'));
      x.send(file);
    });
  }

  VIEWS.publishing = async function () {
    let data = await api('GET', '/api/publishing');
    const F = { account: data.accounts[0], body: '', media: null, later: false, when: '', sel: null, post: null, busy: false, uploading: 0 };
    let poll = null;
    const root = el('div', {});
    const sync = () => { F.sel = F.sel || new Set(data.channels.filter((c) => c.selectable && (c.kind === 'official' || ['linkedin', 'instagram', 'tiktok'].includes(c.id))).map((c) => c.id)); };
    sync();

    const chanName = (id) => (data.channels.find((c) => c.id === id) || { name: id }).name;
    const refreshChannels = async () => {
      const d = await api('GET', '/api/publishing?account=' + encodeURIComponent(F.account));
      data = d;
      for (const id of [...F.sel]) { const c = data.channels.find((x) => x.id === id); if (!c || !c.selectable) F.sel.delete(id); }
    };

    const savePost = async () => {
      const r = await api('POST', '/api/publishing/posts', {
        post_id: F.post && ['draft', 'partial', 'failed'].includes(F.post.status) ? F.post.id : undefined,
        account: F.account, body: F.body, media_id: F.media ? F.media.id : null,
        schedule: F.later ? F.when : '', channels: [...F.sel],
      });
      F.post = r.post; return r.post;
    };

    const stopPoll = () => { if (poll) { clearInterval(poll); poll = null; } };
    const startPoll = () => {
      stopPoll();
      poll = setInterval(async () => {
        if (!document.body.contains(root)) { stopPoll(); return; }
        try {
          const r = await api('GET', '/api/publishing/posts/' + F.post.id);
          F.post = r.post; draw();
          if (!r.post.results.some((x) => x.status === 'running')) {
            stopPoll();
            const ok = r.post.results.filter((x) => ['published', 'scheduled', 'uploaded_private'].includes(x.status)).length;
            toast(ok ? 'اكتمل النشر على القناة الرسمية' : 'انتهت المحاولة، راجع السجل');
            await refreshChannels(); draw();
          }
        } catch (e) { stopPoll(); }
      }, 5000);
    };

    const doPublish = async () => {
      if (F.busy) return;
      if (!F.body.trim() && !F.media) { toast('اكتب نصًا أو ارفع ملفًا أولًا'); return; }
      if (!F.sel.size) { toast('اختر قناة واحدة على الأقل'); return; }
      if (F.later && !F.when) { toast('حدّد وقت الجدولة'); return; }
      const official = data.channels.filter((c) => F.sel.has(c.id) && c.kind === 'official');
      const rest = data.channels.filter((c) => F.sel.has(c.id) && c.kind !== 'official');
      let msg = '';
      if (official.length) msg += `سيُنشر فعليًا الآن على: ${official.map((c) => c.name).join('، ')}${F.later ? ' (مجدول)' : ''}.\n`;
      if (rest.length) msg += `ولن يُنشر شيء على: ${rest.map((c) => c.name).join('، ')}، فقط تُجهَّز مسودة ونص للنسخ.\n`;
      if (!confirm(msg + '\nهل تضغط «انشر»؟')) return;
      F.busy = true; draw();
      try {
        const p = await savePost();
        const r = await api('POST', `/api/publishing/posts/${p.id}/publish`, { channels: [...F.sel] });
        F.post = r.post;
        if (r.post.results.some((x) => x.status === 'running')) startPoll();
        toast('تم، راجع السجل');
      } catch (e) { /* api() already toasted */ } finally { F.busy = false; draw(); }
    };

    const copyRest = async () => {
      const rest = data.channels.filter((c) => F.sel.has(c.id) && c.kind !== 'official');
      if (!F.body.trim()) { toast('اكتب النص أولًا'); return; }
      const limit = Math.min(...(rest.length ? rest : data.channels.filter((c) => c.kind !== 'official')).map((c) => c.limit));
      let txt = F.body.trim(); if (txt.length > limit) { const cut = txt.slice(0, limit - 1); const sp = Math.max(cut.lastIndexOf(' '), cut.lastIndexOf('\n')); txt = (sp > limit * 0.6 ? cut.slice(0, sp) : cut).trimEnd() + '…'; }
      const ok = await copyText(txt);
      toast(ok ? `نُسخ النص (${txt.length} حرفًا) للبقية` : 'تعذّر النسخ، حدّد النص يدويًا');
    };

    const colWrite = () => {
      const acc = el('select', {}, ...data.accounts.map((a) => el('option', { value: a }, a)));
      acc.value = F.account;
      acc.addEventListener('change', async () => { F.account = acc.value; await refreshChannels(); draw(); });
      const ta = el('textarea', { rows: 6, placeholder: 'اكتب هنا النص مرة واحدة…', maxlength: 20000 });
      ta.value = F.body;
      const cnt = el('div', { class: 'pub-hint' }, `${F.body.length} حرف`);
      ta.addEventListener('input', () => { F.body = ta.value; cnt.textContent = `${F.body.length} حرف`; });
      const fileIn = el('input', { type: 'file', accept: 'video/*,image/*', style: 'display:none' });
      fileIn.addEventListener('change', async () => {
        const f = fileIn.files[0]; if (!f) return;
        if (f.size > 100 * 1048576) { toast('الملف أكبر من 100 ميجابايت'); return; }
        F.uploading = 1; draw();
        try {
          const m = await uploadFile(f, (p) => { F.uploading = Math.max(1, p); const b = root.querySelector('#pub-up'); if (b) b.textContent = `جارٍ الرفع ${p}%`; });
          F.media = m;
        } catch (e) { toast(e.message); }
        F.uploading = 0; draw();
      });
      const fileBox = F.media
        ? el('div', { class: 'pub-file' }, el('div', {}, el('b', {}, F.media.name), el('div', { class: 'pub-hint' }, `${F.media.kind === 'video' ? 'فيديو' : F.media.kind === 'image' ? 'صورة' : 'ملف'} · ${fmtSize(F.media.size)} · رُفع مرة واحدة`)),
          el('button', { class: 'btn sm ghost', onclick: () => { F.media = null; draw(); } }, 'إزالة'))
        : el('button', { class: 'btn', id: 'pub-up', disabled: F.uploading ? true : undefined, onclick: () => fileIn.click() }, F.uploading ? 'جارٍ الرفع…' : '⬆ ارفع الملف مرة واحدة');
      const mode = el('select', {}, el('option', { value: 'now' }, 'الآن'), el('option', { value: 'later' }, 'جدولة وقت لاحق'));
      mode.value = F.later ? 'later' : 'now';
      mode.addEventListener('change', () => { F.later = mode.value === 'later'; draw(); });
      const when = el('input', { type: 'datetime-local', style: F.later ? '' : 'display:none' });
      when.value = F.when; when.addEventListener('change', () => { F.when = when.value; });
      return el('section', { class: 'pub-col' },
        el('div', { class: 'pub-head' }, el('b', {}, el('i', {}, '١'), 'اكتب المنشور'), el('span', {}, 'النشر')),
        el('div', { class: 'pub-body' },
          el('div', { class: 'pub-lab' }, 'المشروع / الحساب'), acc,
          el('div', { class: 'pub-lab' }, 'نص المنشور'), ta,
          el('div', { class: 'pub-hint' }, 'يُعدَّل تلقائيًّا لحدّ كل منصة (مثلًا ٥٠٠ حرف لثريدز). عنوان يوتيوب = أول سطر.'), cnt,
          el('div', { class: 'pub-lab' }, 'الملف (صورة أو فيديو)'), fileIn, fileBox,
          el('div', { class: 'pub-lab' }, 'الموعد'), el('div', { class: 'pub-btns' }, mode, when),
          el('div', { class: 'pub-btns' },
            el('button', { class: 'btn pub-gold', onclick: () => { const c = root.querySelector('#pub-col2'); if (c) c.scrollIntoView({ behavior: 'smooth', block: 'start' }); } }, 'التالي: اختيار القنوات'),
            el('button', { class: 'btn pub-out', onclick: async () => {
              if (!F.body.trim() && !F.media) { toast('لا شيء لحفظه'); return; }
              try { await savePost(); await refreshChannels(); toast('حُفظت المسودة'); data.posts = (await api('GET', '/api/publishing?account=' + encodeURIComponent(F.account))).posts; draw(); } catch (e) { /* toasted */ }
            } }, 'حفظ كمسودة'))));
    };

    const colChannels = () => {
      const st = data.youtube;
      const rows = data.channels.map((c) => {
        const cb = el('input', { type: 'checkbox', 'aria-label': c.name, disabled: c.selectable ? undefined : true });
        cb.checked = F.sel.has(c.id) && c.selectable;
        cb.addEventListener('change', () => { cb.checked ? F.sel.add(c.id) : F.sel.delete(c.id); });
        const extra = [];
        if (c.id === 'youtube') {
          if (!st.linked && st.configured) extra.push(el('button', { class: 'btn sm pub-gold', onclick: async () => { const r = await api('GET', '/api/publishing/youtube/start?account=' + encodeURIComponent(F.account)); location.href = r.url; } }, 'اربط يوتيوب'));
          if (st.linked && st.expired) extra.push(el('button', { class: 'btn sm pub-gold', onclick: async () => { const r = await api('GET', '/api/publishing/youtube/start?account=' + encodeURIComponent(st.account || F.account)); location.href = r.url; } }, 'جدّد الربط'));
          if (st.linked && !st.expired) extra.push(el('button', { class: 'btn sm ghost', onclick: async () => { if (confirm('فك ربط يوتيوب؟ لن يُنشر عليه حتى تربطه من جديد.')) { await api('POST', '/api/publishing/youtube/unlink', {}); await refreshChannels(); draw(); } } }, 'فك الربط'));
        }
        return el('div', { class: 'pub-ch' + (c.selectable ? '' : ' off') }, cb,
          el('div', {}, el('div', { class: 'nm' }, c.name), el('div', { class: 'sb' }, c.sub), ...extra),
          el('span', { class: 'pub-badge ' + c.tone }, c.badge));
      });
      return el('section', { class: 'pub-col', id: 'pub-col2' },
        el('div', { class: 'pub-head' }, el('b', {}, el('i', {}, '٢'), 'اختر القنوات'), el('span', {}, 'النشر')),
        el('div', { class: 'pub-body' }, ...rows,
          el('div', { class: 'pub-btns' },
            el('button', { class: 'btn pub-go', disabled: F.busy ? true : undefined, onclick: doPublish }, F.busy ? 'جارٍ…' : 'انشر الآن في الجاهز'),
            el('button', { class: 'btn pub-out', onclick: copyRest }, 'انسخ النص للبقية'))));
    };

    const colLog = () => {
      const p = F.post;
      const list = [];
      if (!p || !p.results.length) list.push(el('div', { class: 'pub-hint' }, 'لا نشر بعد. ستظهر هنا نتيجة كل قناة مع الرابط أو سبب الفشل.'));
      else for (const r of p.results) {
        const [label, tone] = STATUS[r.status] || [r.status, 'off'];
        const ac = [];
        if (['published', 'uploaded_private', 'scheduled'].includes(r.status) && r.url) ac.push(el('a', { class: 'btn sm pub-out', href: r.url, target: '_blank', rel: 'noopener' }, 'فتح الفيديو'));
        if (r.status === 'draft_ready') {
          ac.push(el('button', { class: 'btn sm pub-go', onclick: async () => { const ok = await copyText(r.adapted || p.body); toast(ok ? 'نُسخ النص' : 'تعذّر النسخ'); if (r.open) window.open(r.open, '_blank', 'noopener'); } }, 'نسخ + فتح الصفحة'));
          ac.push(el('button', { class: 'btn sm ghost', onclick: async () => {
            const url = prompt('نشرتَه بنفسك؟ ألصق رابط المنشور (اختياري):', '');
            if (url === null) return;
            try { const x = await api('POST', `/api/publishing/posts/${p.id}/mark`, { channel: r.channel, url: url.trim() }); F.post = x.post; draw(); } catch (e) { /* toasted */ }
          } }, 'تم النشر بنفسي'));
        }
        if (r.status === 'failed') ac.push(el('button', { class: 'btn sm', onclick: async () => { try { const x = await api('POST', `/api/publishing/posts/${p.id}/publish`, { channels: [r.channel] }); F.post = x.post; if (x.post.results.some((y) => y.status === 'running')) startPoll(); draw(); } catch (e) { /* toasted */ } } }, 'أعد المحاولة'));
        list.push(el('div', { class: 'pub-res' }, el('b', {}, r.name), el('span', { class: 'pub-badge ' + tone }, label),
          r.detail ? el('div', { class: 'dt' }, r.detail) : null, ac.length ? el('div', { class: 'ac' }, ...ac) : null));
      }
      const recent = (data.posts || []).slice(0, 8).map((q) => el('div', { class: 'pub-recent', onclick: () => {
        F.post = q; F.account = q.account || F.account; F.body = q.body; F.later = !!q.schedule_at; F.when = '';
        F.media = q.media_id && q.media_ok ? { id: q.media_id, name: q.media_name, size: 0, kind: q.media_kind } : null;
        if (q.channels.length) F.sel = new Set(q.channels.filter((id) => (data.channels.find((c) => c.id === id) || {}).selectable));
        if (q.results.some((x) => x.status === 'running')) startPoll();
        draw();
      } }, el('span', {}, (q.body || q.media_name || 'منشور').slice(0, 38)), el('span', { class: 'pub-hint' }, fmtTime(q.created_at) + ' · ' + ({ draft: 'مسودة', done: 'مكتمل', partial: 'جزئي', failed: 'فشل', running: 'جارٍ' }[q.status] || q.status))));
      return el('section', { class: 'pub-col' },
        el('div', { class: 'pub-head' }, el('b', {}, el('i', {}, '٣'), 'السجل والنتيجة'), el('span', {}, 'النشر')),
        el('div', { class: 'pub-body' }, ...list,
          el('div', { class: 'pub-lab', style: 'margin-top:6px' }, 'قواعد ثابتة'),
          el('div', { class: 'pub-rules' }, ...RULES.map((r) => el('div', {}, '• ' + r))),
          recent.length ? el('div', { class: 'pub-lab', style: 'margin-top:6px' }, 'المنشورات الأخيرة') : null, ...recent));
    };

    const note = () => {
      const st = data.youtube;
      let txt = 'أغلب القنوات تبقى «مسودة / نسخ» إلى أن تُربط الحسابات وتمرّ مراجعات المنصات. الربط يتطلب دخولك أنت. ';
      txt += st.linked && !st.expired ? `يوتيوب فقط جاهز للنشر الفعلي الآن (قناة «${st.channel}»، يُجدَّد الربط كل 7 أيام).`
        : st.linked ? 'ربط يوتيوب انتهى ويحتاج تجديدًا بضغطة واحدة، ولا نشر فعلي قبل ذلك.'
          : 'لا قناة جاهزة للنشر الفعلي الآن: يوتيوب يحتاج ربطًا مرة واحدة من هذه الصفحة.';
      return el('div', { class: 'pub-note' }, el('b', {}, 'الحدّ الصادق: '), txt);
    };

    function draw() {
      root.replaceChildren(
        el('div', { class: 'page-head' }, el('div', {}, el('h1', {}, 'النشر'),
          el('p', { class: 'muted' }, 'اكتب المنشور وارفع الملف مرة واحدة، ثم اختر القنوات. الزر الحقيقي للنشر يظهر فقط للقناة المربوطة رسميًا.'))),
        ...(data.paused ? [el('div', { class: 'pub-note', style: 'margin:0 0 14px' }, 'التنفيذ موقوف (الإيقاف الطارئ). لن يُنشر شيء حتى تستأنف.')] : []),
        el('div', { class: 'pub-grid' }, colWrite(), colChannels(), colLog()), note());
    }
    draw();
    if (F.post && F.post.results.some((x) => x.status === 'running')) startPoll();
    return root;
  };
})();

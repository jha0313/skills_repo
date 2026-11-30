(function () {
  'use strict';
  const cards = Array.from(document.querySelectorAll('[data-decision-id]'));
  const batchStatus = document.querySelector('[data-decision-batch-status]');
  const batchCopy = document.querySelector('[data-decision-batch-copy]');
  let busy = false;
  const ready = (async function () {
    try { return window.claude ? await window.claude.use('comments') : null; }
    catch (_) { return null; }
  }());
  function status(card, text) {
    const line = card.querySelector('[data-decision-status]');
    line.textContent = text;
    line.dataset.decisionSent = String(text.startsWith('보냄 '));
  }
  function key(card) {
    return 'chief:decision:' + JSON.stringify([card.dataset.decisionPage, card.dataset.decisionId, card.dataset.decisionFp]);
  }
  function choose(card, kind) {
    card.querySelector('[data-decision-choice]').value = kind;
    card.querySelectorAll('[data-decision-action]').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.decisionAction === kind));
    });
  }
  function answer(card, kind) {
    const memo = Array.from(card.querySelector('[data-decision-memo]').value.replace(/[\u0000-\u001f\u007f\u2028\u2029]/g, ' ').trim()).slice(0, 500).join('');
    if (!['예', '아니오', '메모'].includes(kind)) {
      status(card, '묶음 답을 먼저 골라 주세요.'); return null;
    }
    if (kind === '메모' && !memo) { status(card, '메모를 먼저 적어 주세요.'); return null; }
    return { card: card, kind: kind, memo: memo,
      text: '[결정] ' + card.dataset.decisionPage + ' · ' + card.dataset.decisionId + ' · ' + kind + ' · 지문 ' + card.dataset.decisionFp + (memo ? ' · 메모: ' + memo : '') };
  }
  function remember(a, message) {
    choose(a.card, a.kind);
    status(a.card, message);
    try { localStorage.setItem(key(a.card), JSON.stringify({ kind: a.kind, memo: a.memo, message: message })); } catch (_) {}
  }
  async function fallback(answers, text, why) {
    let copied = false;
    try { await navigator.clipboard.writeText(text); copied = true; } catch (_) {}
    const message = why + (copied ? ' 답을 복사했어요. ' : '아래 답을 복사해 ') + 'chief에게 붙여 넣어 주세요. (직접 전송 안 됨)';
    answers.forEach(function (a) {
      const pre = a.card.querySelector('[data-decision-copy]');
      pre.textContent = a.text; pre.hidden = false;
      remember(a, message + ' · ' + a.kind + (a.memo ? ' · 메모: ' + a.memo : ''));
    });
    if (answers.length > 1) {
      batchStatus.textContent = message;
      batchCopy.textContent = text; batchCopy.hidden = false;
    }
  }
  async function deliver(answers) {
    if (busy || !answers.length) { return; }
    busy = true;
    const buttons = document.querySelectorAll('.chief-dk button, .chief-dk select, .chief-dk textarea, .chief-dk input');
    buttons.forEach(function (b) { b.disabled = true; });
    const text = answers.map(function (a) { return a.text; }).join('\n');
    try {
      // comments accepts at most 4 KiB UTF-8 per write. Keep a batch intact.
      if (new TextEncoder().encode(text).length > 4096) {
        await fallback(answers, text, '한 번에 보낼 수 있는 크기를 넘었어요.'); return;
      }
      const C = await ready;
      let available = '';
      try { if (C) { available = await C.canSendToClaude(); } } catch (_) {}
      if (available !== 'available') {
        await fallback(answers, text, available === 'no_session' ? '받을 chief 세션이 없어요.' : '이 화면에서는 지금 보낼 수 없어요.'); return;
      }
      answers.forEach(function (a) { status(a.card, '보내는 중…'); });
      const anchor = await C.anchorFor(answers.length === 1 ? answers[0].card : document.getElementById('chief-decision-banner'));
      await C.sendToClaude({ anchor: anchor, text: text });
      answers.forEach(function (a) {
        const message = '보냄 ' + new Date().toLocaleTimeString() + ' · ' + a.kind + (a.memo ? ' · 메모: ' + a.memo : '') + ' · chief가 확인할 답';
        remember(a, message);
        a.card.querySelector('[data-decision-copy]').hidden = true;
        a.card.querySelector('[data-decision-select]').checked = false;
      });
      if (answers.length > 1) { batchStatus.textContent = answers.length + '개 답을 한 글로 보냈어요.'; batchCopy.hidden = true; }
    } catch (e) {
      const code = e && e.code;
      const message = code === 'consent_required' ? '댓글 권한을 허용한 뒤 다시 눌러 주세요. 보내지 않았어요.' :
        code === 'claude_unavailable' ? 'chief 세션이 받지 못했어요. 보내지 않았어요.' :
        '전송 결과를 확인하지 못했어요. chief 대화에서 받은 답을 확인한 뒤 다시 눌러 주세요.';
      answers.forEach(function (a) { status(a.card, message); });
      batchStatus.textContent = message;
    } finally {
      busy = false;
      buttons.forEach(function (b) { b.disabled = false; });
    }
  }
  cards.forEach(function (card) {
    try {
      const saved = JSON.parse(localStorage.getItem(key(card)));
      if (saved && ['예', '아니오', '메모'].includes(saved.kind) && typeof saved.memo === 'string' && typeof saved.message === 'string') {
        choose(card, saved.kind);
        card.querySelector('[data-decision-memo]').value = saved.memo.slice(0, 500);
        status(card, saved.message);
      }
    } catch (_) {}
    card.querySelectorAll('[data-decision-action]').forEach(function (button) {
      button.addEventListener('click', function () {
        if (busy) { return; }
        choose(card, button.dataset.decisionAction);
        const a = answer(card, button.dataset.decisionAction);
        if (a) { deliver([a]); }
      });
    });
    card.querySelector('[data-decision-choice]').addEventListener('change', function (e) {
      choose(card, e.target.value);
      card.querySelector('[data-decision-select]').checked = !!e.target.value;
    });
  });
  const batchButton = document.querySelector('[data-decision-batch]');
  if (batchButton) {
    batchButton.addEventListener('click', function () {
      if (busy) { return; }
      const selected = cards.filter(function (c) { return c.querySelector('[data-decision-select]').checked; });
      if (!selected.length) { batchStatus.textContent = '묶어서 보낼 카드를 먼저 골라 주세요.'; return; }
      const answers = selected.map(function (c) { return answer(c, c.querySelector('[data-decision-choice]').value); });
      if (answers.some(function (a) { return !a; })) { batchStatus.textContent = '고른 카드의 답과 메모를 확인해 주세요.'; return; }
      deliver(answers);
    });
  }
  (async function () {
    const how = document.querySelector('[data-decision-how]');
    if (!how) { return; }
    let available = '';
    try { const C = await ready; if (C) { available = await C.canSendToClaude(); } } catch (_) {}
    how.textContent = available === 'available' ? '예·아니오·메모를 누르면 chief 세션에 보내요. 답은 다시 바꿔 보낼 수 있어요.' : '직접 보낼 수 없으면 답을 복사해 드려요. chief에게 붙여 넣어 주세요.';
  }());
}());

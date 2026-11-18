/* =============================================================================
 * 데이터 저장소 › raw 토픽 스키마 (DQ 규칙)
 * =============================================================================
 * 규칙 rw(MinIO 설정 버킷) · 검증 · SR 등록 · 매퍼 재기동은 data-layer-api(/api/quality/*)가
 * 직접 수행한다. 이 화면은 편집 UI 만 담당한다.
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api, toast = DL.toast;

  var state = {
    items: [],
    topic: null,      // 선택된 토픽
    original: ''      // 마지막으로 로드/저장된 본문 — 편집 여부 판정 기준
  };

  function find(topic) {
    return state.items.filter(function (i) { return i.topic === topic; })[0];
  }

  /** raw.qm.qm-chemical.batches → batches (목록에는 꼬리만 보여준다) */
  function shortName(topic) { return topic.split('.').pop(); }

  function isDirty() {
    return !$('#s-editor').disabled && $('#s-editor').value !== state.original;
  }

  // ---------------------------------------------------------------- 로드
  function load(keepTopic) {
    var want = keepTopic || state.topic;
    $('#s-list').innerHTML = '<li class="topic-skeleton"><div class="skeleton"></div></li>' +
                             '<li class="topic-skeleton"><div class="skeleton"></div></li>' +
                             '<li class="topic-skeleton"><div class="skeleton"></div></li>';

    return api('/quality/schemas').then(function (data) {
      state.items = (data && data.items) || [];
      renderList();
      syncApplyAll();
      if (!state.items.length) {
        clearEditor('등록된 규칙이 없습니다');
        return;
      }
      // 새로고침 후에도 보던 토픽을 유지한다 (없어졌으면 첫 번째)
      open(find(want) ? want : state.items[0].topic, true);
    }).catch(DL.onError(function (err) {
      state.items = [];
      $('#s-count').textContent = 0;
      $('#s-list').innerHTML = html`<li class="topic-empty">${err.message}</li>`;
      $('#s-apply-all').hidden = true;
      clearEditor('불러오지 못했습니다');
      toast(err.message, 'error');
    }));
  }

  // ---------------------------------------------------------------- 목록
  function renderList() {
    $('#s-count').textContent = state.items.length;
    $('#s-list').innerHTML = state.items.map(function (it) {
      var badge = it.parse_error
        ? '<span class="ver ver-bad">오류</span>'
        : it.changed
          ? '<span class="ver ver-warn">미적용</span>'
          : it.registered_version
            ? html`<span class="ver">v${it.registered_version}</span>`
            : '<span class="ver ver-muted">미등록</span>';

      return html`<li>
        <button type="button" class="topic-item ${it.topic === state.topic ? 'is-active' : ''}"
                data-topic="${it.topic}" title="${it.topic}">
          <span class="topic-name">${shortName(it.topic)}</span>${[badge]}
        </button>
      </li>`;
    }).join('');
  }

  // ---------------------------------------------------------------- 편집기
  function clearEditor(message) {
    state.topic = null;
    state.original = '';
    $('#s-file').textContent = message;
    $('#s-editor').value = '';
    $('#s-editor').disabled = true;
    $('#s-save').disabled = true;
    $('#s-apply').disabled = true;   // 고른 토픽이 없으면 적용 대상도 없다
    $('#s-dirty').hidden = true;
    $('#s-error').hidden = true;
  }

  /** 편집 중이면 확인을 거친다 — 토픽을 바꾸면 편집분이 사라지므로. */
  function open(topic, force) {
    if (!force && isDirty()) {
      DL.confirm('저장하지 않은 변경이 있습니다', '다른 토픽으로 이동하면 편집 내용이 사라집니다.',
        '이동', true, function () { DL.confirmClose(); open(topic, true); });
      return;
    }

    var item = find(topic);
    if (!item) return;
    state.topic = topic;
    state.original = item.parse_error ? '' : JSON.stringify(item.schema, null, 2);

    $('#s-file').textContent = topic + '.schema.json';
    $('#s-editor').value = state.original;
    $('#s-editor').disabled = false;
    $('#s-apply').disabled = false;
    if (item.parse_error) showError('파일을 읽지 못했습니다 — ' + item.parse_error);
    else hideError();

    syncDirty();
    renderList();
  }

  function syncDirty() {
    var dirty = isDirty();
    $('#s-dirty').hidden = !dirty;
    $('#s-save').disabled = !dirty;
  }

  function showError(message) {
    $('#s-error').textContent = message;
    $('#s-error').hidden = false;
  }

  function hideError() { $('#s-error').hidden = true; }

  // ---------------------------------------------------------------- 저장
  function save() {
    var parsed;
    try {
      parsed = JSON.parse($('#s-editor').value || '');
    } catch (e) {
      return showError('JSON 형식이 올바르지 않습니다: ' + e.message);
    }
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return showError('스키마는 { } 형태의 객체여야 합니다.');
    }

    $('#s-save').disabled = true;
    api('/quality/schemas/' + encodeURIComponent(state.topic), { method: 'PUT', body: parsed })
      .then(function (res) {
        // 검증 실패는 ok:false + errors 로 온다 (이때 파일은 바뀌지 않는다)
        if (!res || !res.ok) {
          showError(((res && res.errors) || ['저장에 실패했습니다']).join('\n'));
          syncDirty();
          return;
        }
        hideError();
        toast('저장했습니다 — 적용해야 매퍼에 반영됩니다', 'ok');
        return load(state.topic);
      })
      .catch(DL.onError(function (err) {
        showError(err.message);
        syncDirty();
      }));
  }

  // ---------------------------------------------------------------- 적용
  /** 변경분(적용 대기) 개수에 따라 '변경분 전체 적용' 버튼을 보였다 감춘다. */
  function syncApplyAll() {
    var pending = state.items.filter(function (i) { return i.changed; });
    $('#s-apply-all').hidden = pending.length < 2;
    $('#s-apply-all-label').textContent = '변경분 전체 적용 (' + pending.length + ')';
  }

  /** topics=null 이면 변경분 전체, 배열이면 그 토픽만. */
  function apply(topics) {
    var targets = topics
      ? state.items.filter(function (i) { return topics.indexOf(i.topic) >= 0; })
      : state.items.filter(function (i) { return i.changed; });
    var names = targets.map(function (i) { return shortName(i.topic); }).join(', ');
    var pending = targets.filter(function (i) { return i.changed; });

    var desc = !targets.length
      ? '적용할 토픽이 없습니다.'
      : !pending.length
        ? names + ' 은(는) 등록본과 같습니다. 등록도 재기동도 하지 않고 상태만 확인합니다.'
        : pending.map(function (i) { return shortName(i.topic); }).join(', ') +
          ' 규칙을 Schema Registry 에 등록하고, 해당 매퍼만 재기동합니다. 재기동은 배치 드레인까지 최대 3분 걸립니다.';

    DL.confirm('규칙을 적용할까요?', desc, '적용', false, function () {
      DL.confirmClose();
      var isAll = !topics;
      var btn = isAll ? $('#s-apply-all') : $('#s-apply');
      var label = isAll ? $('#s-apply-all-label') : $('#s-apply-label');
      var before = label.textContent;
      btn.disabled = true;
      label.textContent = '적용 중…';   // 재기동 드레인까지 최대 3분 — 버튼으로 진행 중임을 보인다

      api('/quality/apply', { method: 'POST', body: { topics: topics || null } })
        .then(function (res) {
          if (!res || !res.ok) {
            var errors = ((res && res.errors) || ['적용에 실패했습니다']).join('\n');
            showError('[' + ((res && res.stage) || 'error') + '] ' + errors);
            toast('적용하지 못했습니다', 'error');
          } else {
            hideError();
            report(res);
          }
          return load(state.topic);
        })
        .catch(DL.onError(function (err) {
          showError(err.message);
          toast(err.message, 'error');
        }))
        .finally(function () {
          btn.disabled = false;
          label.textContent = before;
        });
    });
  }

  function report(res) {
    var registered = (res.registered || []).length;
    if (!registered) {
      toast('변경된 규칙이 없습니다', 'ok');
      return;
    }
    toast(registered + '건 등록 · 매퍼 ' + (res.restarted || []).length + '개 재기동', 'ok');
    // 매퍼가 안 떠 있어 재기동을 못 한 토픽 — 규칙은 이미 등록됐고 다음 기동 때 반영된다
    if ((res.skipped || []).length) {
      toast((res.skipped || []).length + '개 토픽은 매퍼 미기동 — 다음 기동 때 반영됩니다');
    }
  }

  // ---------------------------------------------------------------- 이벤트 바인딩
  $('#s-refresh').addEventListener('click', function () {
    if (!isDirty()) return load();
    DL.confirm('저장하지 않은 변경이 있습니다', '새로고침하면 편집 내용이 사라집니다.',
      '새로고침', true, function () { DL.confirmClose(); load(); });
  });
  $('#s-save').addEventListener('click', save);
  $('#s-apply').addEventListener('click', function () {
    if (state.topic) apply([state.topic]);
  });
  $('#s-apply-all').addEventListener('click', function () { apply(null); });
  $('#s-editor').addEventListener('input', syncDirty);

  $('#s-list').addEventListener('click', function (e) {
    var btn = e.target.closest('[data-topic]');
    if (btn && btn.dataset.topic !== state.topic) open(btn.dataset.topic);
  });

  $('#s-help').addEventListener('click', function () { $('#s-modal').hidden = false; });
  document.querySelectorAll('[data-s-close]').forEach(function (el) {
    el.addEventListener('click', function () { $('#s-modal').hidden = true; });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && $('#confirm').hidden && !$('#s-modal').hidden) $('#s-modal').hidden = true;
  });

  DL.registerPage('schema', {
    title: 'raw 스키마',
    // 편집 중이면 다시 들어와도 새로 읽지 않는다 (다른 화면 다녀오는 사이 편집분이 날아가지 않도록)
    enter: function () { if (!isDirty()) load(); },
    reset: function () { $('#s-modal').hidden = true; }
  });
})();

/* =============================================================================
 * 데이터 저장소 › 데이터레이어 객체 조회 (설정 버킷)
 * =============================================================================
 * 파이프라인이 읽는 설정·스키마는 전부 MinIO 설정 버킷에 있다(컨테이너에 파일 마운트 없음).
 * 이 화면은 버킷 내용을 종류별로 나눠 보여주고, 토픽 설정(yaml)만 편집을 허용한다.
 *
 * 읽기 전용인 이유
 *   _codes.yaml  모든 토픽이 같이 쓰는 코드사전 → 전 매퍼 재기동이 전제라 레포에서 고친다
 *   avsc         와이어 계약 — 바꾸면 mapper/consumer 코드도 같이 바뀌어야 한다
 *   raw 규칙     'raw 스키마' 화면이 검증·SR 등록·매퍼 재기동까지 묶어서 담당한다
 *   connect_json 'CDC 등록' 화면이 붙여넣어 쓰는 예시일 뿐 코드가 읽지 않는다
 *
 * 목록/본문/저장/적용은 data-layer-api(/api/objects/*)가 수행한다. 이 화면은 UI 만 담당한다.
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api, toast = DL.toast;

  // kind → 화면 그룹. 순서가 곧 탭 순서다 (백엔드 config_admin._KINDS + codes_config 특례와 1:1)
  var GROUPS = [
    { kind: 'topic_config',   label: '토픽 설정',      tag: 'YAML' },
    { kind: 'codes_config',   label: '공용 코드사전',   tag: 'YAML' },  // _codes.yaml → 읽기전용(레포에서 수정)
    { kind: 'raw_rule',       label: '데이터 품질 규칙', tag: 'JSON' },
    { kind: 'avro_schema',    label: 'Avro 스키마',    tag: 'AVSC' },
    { kind: 'connector_json', label: 'CDC 커넥터',     tag: 'JSON' },
    { kind: 'other',          label: '기타',           tag: '' }
  ];

  var state = {
    items: [],
    kind: GROUPS[0].kind,   // 선택된 탭 — 목록에 무엇을 보일지만 정한다(편집기는 건드리지 않음)
    key: null,              // 선택된 오브젝트 키
    editable: false,
    original: ''            // 마지막으로 로드/저장된 본문 — 편집 여부 판정 기준
  };

  function group(kind) {
    return GROUPS.filter(function (g) { return g.kind === kind; })[0] || GROUPS[0];
  }

  function itemsOf(kind) {
    return state.items.filter(function (i) { return i.kind === kind; });
  }

  function find(key) {
    return state.items.filter(function (i) { return i.key === key; })[0];
  }

  /** config/topics/raw.qm.qm-chemical.batches.yaml → raw.qm.qm-chemical.batches.yaml (목록에는 파일명만) */
  function shortName(key) { return key.split('/').pop(); }

  /** config/topics/raw.qm.qm-chemical.batches.yaml → raw.qm.qm-chemical.batches (저장 API 의 path 파라미터 = 토픽 이름) */
  function topicOf(key) { return shortName(key).replace(/\.yaml$/, ''); }

  function kb(size) {
    return size < 1024 ? size + ' B' : (size / 1024).toFixed(1) + ' KB';
  }

  function isDirty() {
    return !$('#o-editor').disabled && $('#o-editor').value !== state.original;
  }

  // ---------------------------------------------------------------- 로드
  function load(keepKey) {
    var want = keepKey || state.key;
    $('#o-list').innerHTML = '<li class="topic-skeleton"><div class="skeleton"></div></li>' +
                             '<li class="topic-skeleton"><div class="skeleton"></div></li>' +
                             '<li class="topic-skeleton"><div class="skeleton"></div></li>';

    return api('/objects').then(function (data) {
      state.items = (data && data.items) || [];
      $('#o-bucket').textContent = (data && data.bucket) || '–';
      if (!state.items.length) {
        renderTabs();
        renderList();
        clearEditor('버킷이 비어 있습니다 — minio-init 을 실행하세요');
        return;
      }
      // 탭/목록은 open() 이 연 객체 기준으로 그린다 (탭이 그 객체 쪽으로 따라오도록)
      open(find(want) ? want : state.items[0].key, true);
    }).catch(DL.onError(function (err) {
      state.items = [];
      renderTabs();
      $('#o-count').textContent = 0;
      $('#o-list').innerHTML = html`<li class="topic-empty">${err.message}</li>`;
      clearEditor('불러오지 못했습니다');
      toast(err.message, 'error');
    }));
  }

  // ---------------------------------------------------------------- 종류 탭
  /** 비어 있는 종류는 탭을 만들지 않는다 — 종류가 늘어도 화면에 빈 탭이 쌓이지 않게. */
  function renderTabs() {
    $('#o-tabs').innerHTML = GROUPS.map(function (g) {
      var n = itemsOf(g.kind).length;
      if (!n) return '';
      return html`<button type="button" class="seg-btn ${g.kind === state.kind ? 'is-active' : ''}"
                          data-kind="${g.kind}">${g.label} ${String(n)}</button>`;
    }).join('');
  }

  // ---------------------------------------------------------------- 목록 (선택된 종류만)
  function renderList() {
    var g = group(state.kind);
    var rows = itemsOf(state.kind);

    $('#o-kind').textContent = g.label;
    $('#o-count').textContent = rows.length;
    $('#o-kind-tag').textContent = g.tag;
    $('#o-kind-tag').hidden = !g.tag;
    // '토픽 추가'는 토픽 설정에만 해당한다 → 다른 탭에서는 숨긴다
    $('#o-new').hidden = state.kind !== 'topic_config';

    $('#o-list').innerHTML = rows.map(function (it) {
      // 편집 가능한 것만 배지를 단다 — 나머지는 클릭해도 읽기 전용이라는 걸 목록에서 알린다
      var badge = it.editable
        ? '<span class="ver ver-warn">편집</span>'
        : '<span class="ver ver-muted">읽기</span>';
      return html`<li>
        <button type="button" class="topic-item ${it.key === state.key ? 'is-active' : ''}"
                data-key="${it.key}" title="${it.key}">
          <span class="topic-name">${shortName(it.key)}</span>${[badge]}
        </button>
      </li>`;
    }).join('');
  }

  // ---------------------------------------------------------------- 편집기 / 뷰어
  function clearEditor(message) {
    state.key = null;
    state.editable = false;
    state.original = '';
    $('#o-file').textContent = message;
    $('#o-meta').textContent = '';
    $('#o-editor').value = '';
    $('#o-editor').disabled = true;
    $('#o-save').disabled = true;
    $('#o-readonly').hidden = true;
    $('#o-dirty').hidden = true;
    $('#o-error').hidden = true;
  }

  /** 편집 중이면 확인을 거친다 — 다른 오브젝트로 옮기면 편집분이 사라지므로. */
  function open(key, force) {
    if (!force && isDirty()) {
      DL.confirm('저장하지 않은 변경이 있습니다', '다른 객체로 이동하면 편집 내용이 사라집니다.',
        '이동', true, function () { DL.confirmClose(); open(key, true); });
      return;
    }

    var item = find(key);
    if (!item) return;
    state.key = key;
    state.editable = item.editable;
    state.kind = item.kind;   // 목록 탭이 연 객체 쪽으로 따라온다
    $('#o-file').textContent = key;
    $('#o-meta').textContent = kb(item.size) + (item.modified ? ' · ' + item.modified.slice(0, 19).replace('T', ' ') : '');
    $('#o-editor').value = '불러오는 중…';
    $('#o-editor').disabled = true;
    $('#o-save').disabled = true;
    $('#o-readonly').hidden = item.editable;
    hideError();
    renderTabs();
    renderList();

    api('/objects/content?key=' + encodeURIComponent(key)).then(function (data) {
      if (state.key !== key) return;   // 그 사이 다른 걸 골랐으면 버린다
      state.original = (data && data.text) || '';
      $('#o-editor').value = state.original;
      $('#o-editor').disabled = !item.editable;   // 읽기 전용은 textarea 를 잠근다
      syncDirty();
    }).catch(DL.onError(function (err) {
      if (state.key !== key) return;
      $('#o-editor').value = '';
      showError(err.message);
    }));
  }

  function syncDirty() {
    var dirty = isDirty();
    $('#o-dirty').hidden = !dirty;
    $('#o-save').disabled = !dirty;
  }

  function showError(message) {
    $('#o-error').textContent = message;
    $('#o-error').hidden = false;
  }

  function hideError() { $('#o-error').hidden = true; }

  // ---------------------------------------------------------------- 저장 (토픽 설정만)
  function save() {
    if (!state.editable) return;
    $('#o-save').disabled = true;
    api('/objects/topic/' + encodeURIComponent(topicOf(state.key)),
        { method: 'PUT', body: { text: $('#o-editor').value } })
      .then(function (res) {
        // 검증 실패는 ok:false + errors 로 온다 (이때 버킷 오브젝트는 안 바뀐다)
        if (!res || !res.ok) {
          showError(((res && res.errors) || ['저장에 실패했습니다']).join('\n'));
          syncDirty();
          return;
        }
        hideError();
        toast('저장했습니다 — 워커가 재기동할 때 반영됩니다', 'ok');
        return load(state.key);
      })
      .catch(DL.onError(function (err) {
        showError(err.message);
        syncDirty();
      }));
  }

  // ---------------------------------------------------------------- 토픽 추가
  function openNew() {
    $('#o-f-topic').value = '';
    $('#o-f-error').hidden = true;
    $('#o-modal').hidden = false;
    $('#o-f-topic').focus();
  }

  function closeNew() { $('#o-modal').hidden = true; }

  function create(e) {
    e.preventDefault();
    var topic = $('#o-f-topic').value.trim();
    if (!topic) return;

    api('/objects/topic', { method: 'POST', body: { topic: topic } })
      .then(function (res) {
        // 이름 형식 오류 / 중복은 ok:false + errors — 모달을 닫지 않고 그 자리에 보여준다
        if (!res || !res.ok) {
          $('#o-f-error').textContent = ((res && res.errors) || ['만들지 못했습니다']).join('\n');
          $('#o-f-error').hidden = false;
          return;
        }
        closeNew();
        toast(topic + ' 토픽 설정을 만들었습니다', 'ok');
        return load(res.key);   // 만든 객체를 바로 편집기에 연다
      })
      .catch(DL.onError(function (err) {
        $('#o-f-error').textContent = err.message;
        $('#o-f-error').hidden = false;
      }));
  }

  // ---------------------------------------------------------------- 이벤트 바인딩
  $('#o-new').addEventListener('click', openNew);
  $('#o-form').addEventListener('submit', create);
  document.querySelectorAll('[data-o-close]').forEach(function (el) {
    el.addEventListener('click', closeNew);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && $('#confirm').hidden && !$('#o-modal').hidden) closeNew();
  });

  $('#o-refresh').addEventListener('click', function () {
    if (!isDirty()) return load();
    DL.confirm('저장하지 않은 변경이 있습니다', '새로고침하면 편집 내용이 사라집니다.',
      '새로고침', true, function () { DL.confirmClose(); load(); });
  });
  $('#o-save').addEventListener('click', save);
  $('#o-editor').addEventListener('input', syncDirty);

  // 탭은 '목록 필터'일 뿐이라 편집기를 건드리지 않는다 → 저장 확인(isDirty)이 필요 없다.
  // (다른 탭을 둘러봐도 편집 중이던 객체는 오른쪽에 그대로 남는다)
  $('#o-tabs').addEventListener('click', function (e) {
    var btn = e.target.closest('[data-kind]');
    if (!btn || btn.dataset.kind === state.kind) return;
    state.kind = btn.dataset.kind;
    renderTabs();
    renderList();
  });

  $('#o-list').addEventListener('click', function (e) {
    var btn = e.target.closest('[data-key]');
    if (btn && btn.dataset.key !== state.key) open(btn.dataset.key);
  });

  DL.registerPage('objects', {
    title: '데이터레이어 객체',
    // 편집 중이면 다시 들어와도 새로 읽지 않는다 (다른 화면 다녀오는 사이 편집분이 날아가지 않도록)
    enter: function () { if (!isDirty()) load(); },
    reset: function () { closeNew(); }
  });
})();

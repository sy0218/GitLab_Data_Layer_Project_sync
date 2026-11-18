/* =============================================================================
 * 수집 › 실시간 등록 — realtime_source CRUD 화면
 * =============================================================================
 * 배치 등록(page_jobs.js)의 축약판이다. 스케줄/프로세서가 없고, 대신 소스 유형이
 * '개발 중' 상태를 가진다 — 그 판정은 서버(/realtime/options 의 available)가 내리고
 * 이 파일은 그리기만 한다. 여기서 유형을 하드코딩하면 화면과 검증이 갈라진다.
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api, toast = DL.toast;

  // 유형별 config 필드 — data_layer_tcp_socket/runner.py 가 실제로 읽는 키와 1:1
  // (select 의 값 목록은 runner 의 _FORMATS / schemas.py 의 REALTIME_FORMATS 와 같아야 한다)
  var CONFIG_FIELDS = {
    TCP_SOCKET: [
      { key: 'port', label: '수신 포트', type: 'number', placeholder: '9099', def: 9099, required: true,
        hint: '장비가 접속할 포트. 소스마다 달라야 합니다.' },
      { key: 'format', label: '구분자', def: 'ndjson',
        select: [
          { v: 'ndjson', t: 'ndjson — 한 줄 = JSON 객체' },
          { v: 'json',   t: 'json — 한 줄 = JSON 객체 또는 배열' },
          { v: 'comma',  t: '쉼표  ,' },
          { v: 'tab',    t: '탭  \\t' },
          { v: 'pipe',   t: '파이프  |' }
        ],
        hint: '장비가 한 줄을 무엇으로 나눠 보내는지 고릅니다.' },
      { key: 'fields', label: '필드명', placeholder: 'id,num,passwd', full: true,
        hint: '쉼표로 구분해 보내는 순서대로 적습니다 (구분자가 쉼표/탭/파이프일 때 필수). JSON 이면 비워둡니다.' }
    ]
  };

  var state = {
    sources: [],
    options: { source_types: [], topics: [] },
    collector: null,     // 수집기 컨테이너 상태 (등록 상태와 별개)
    filter: 'all',
    editing: null,
    type: 'TCP_SOCKET'
  };

  function typeInfo(value) {
    return (state.options.source_types || []).filter(function (t) {
      return t.value === value;
    })[0] || null;
  }

  // ---------------------------------------------------------------- 로드
  function loadAll() {
    loadCollector();
    return loadOptions().then(function () {
      return api('/realtime');
    }).then(function (sources) {
      state.sources = sources || [];
      renderStats();
      renderTable();
    }).catch(DL.onError(function (err) {
      toast(err.message, 'error');
      renderEmpty('불러오지 못했습니다', err.message);
    }));
  }

  /**
   * 수집기 컨테이너 상태 — 목록의 토글은 '등록 상태(DB)'라서 컨테이너가 내려가 있어도
   * 계속 '수신 중' 으로 보인다. 그 간극을 여기서 메운다.
   * 실패해도 목록은 그대로 쓸 수 있으므로 표시만 바꾼다.
   */
  function loadCollector() {
    return api('/realtime/collector').then(function (status) {
      state.collector = status || null;
      renderCollector();
      renderStats();
    }).catch(DL.onError(function () {
      state.collector = null;
      renderCollector();
      renderStats();
    }));
  }

  function renderCollector() {
    var c = state.collector;
    var meta = $('#rt-collector');
    var alertBox = $('#rt-alert');

    if (!c) {
      meta.textContent = '· 수집기 상태 확인 실패';
      alertBox.hidden = true;   // 조회 실패를 '중지'로 단정하지 않는다
      return;
    }

    if (c.running) {
      meta.textContent = '· 수집기 실행 중' + (c.status_text ? ' (' + c.status_text + ')' : '');
      alertBox.hidden = true;
      return;
    }

    // 조회 실패 / 컨테이너 없음 / 중지 — 세 가지를 구분해서 알려준다
    if (c.error) {
      meta.textContent = '· 수집기 상태 확인 실패';
      $('#rt-alert-title').textContent = '수집기 상태를 확인할 수 없습니다';
      $('#rt-alert-desc').textContent = c.error;
    } else if (!c.found) {
      meta.textContent = '· 수집기 컨테이너 없음';
      $('#rt-alert-title').textContent = '수집기 컨테이너가 없습니다 (' + c.container + ')';
      $('#rt-alert-desc').textContent =
        'docker compose up -d tcp-socket-collector 로 먼저 올려주세요. 등록만 해두면 수신되지 않습니다.';
    } else {
      meta.textContent = '· 수집기 중지 (' + (c.status_text || c.state) + ')';
      $('#rt-alert-title').textContent = '수집기가 실행 중이 아닙니다 (' + c.state + ')';
      $('#rt-alert-desc').textContent =
        '아래 목록의 ‘수신 중’ 은 등록 상태입니다 — 컨테이너가 떠 있지 않으면 실제로는 아무것도 수신하지 않습니다.';
    }
    alertBox.hidden = false;
  }

  function loadOptions() {
    return api('/realtime/options').then(function (options) {
      state.options = options || state.options;
    }).catch(DL.onError(function () {
      state.options = { source_types: [], topics: [] };
    }));
  }

  // ---------------------------------------------------------------- 렌더링
  function renderStats() {
    var total = state.sources.length;
    var on = state.sources.filter(function (s) { return s.enabled; }).length;
    var ports = state.sources.filter(function (s) {
      return s.enabled && s.source_type === 'TCP_SOCKET' && (s.config || {}).port;
    }).map(function (s) { return s.config.port; });

    $('#rt-stat-total').textContent = total;
    $('#rt-stat-enabled').textContent = on;
    $('#rt-stat-disabled').textContent = total - on;
    // '수신 중' 은 등록 상태다 → 실제 수신 여부(컨테이너)를 바로 아래에 붙여 오해를 막는다
    $('#rt-stat-enabled-foot').textContent =
      !total ? ' '
      : !state.collector ? '등록 상태 · 수집기 상태 확인 실패'
      : state.collector.running ? '등록 상태 · 수집기 실행 중'
      : '등록 상태 · 수집기 중지 — 실제 수신 안 됨';
    $('#rt-stat-ports').textContent = ports.length || '–';
    $('#rt-stat-ports-foot').textContent = ports.length ? ports.sort().join(', ') : ' ';
  }

  function renderEmpty(title, desc, withCta) {
    $('#rt-tbody').innerHTML = DL.emptyRow(6, '📡', title, desc,
      withCta ? ['<button class="btn btn-primary" onclick="document.getElementById(\'rt-new\').click()">소스 등록하기</button>'] : '');
  }

  function visibleSources() {
    if (state.filter === 'on') return state.sources.filter(function (s) { return s.enabled; });
    if (state.filter === 'off') return state.sources.filter(function (s) { return !s.enabled; });
    return state.sources;
  }

  function renderTable() {
    var list = visibleSources();
    if (!list.length) {
      if (!state.sources.length) renderEmpty('아직 등록된 실시간 소스가 없어요', '장비 스트림을 받을 소스를 등록해 보세요.', true);
      else renderEmpty('조건에 맞는 소스가 없어요', '필터를 바꿔보세요.');
      return;
    }

    $('#rt-tbody').innerHTML = list.map(function (src) {
      var cfg = src.config || {};
      var info = typeInfo(src.source_type);
      var where = src.source_type === 'TCP_SOCKET'
        ? 'TCP :' + (cfg.port || '?') + (cfg.format ? ' · ' + cfg.format : '')
        : '—';

      return html`<tr>
        <td>
          <div class="cell-name">${src.source_name}</div>
          ${info && !info.available ? ['<div class="cell-sub is-bad">개발 중 — 수집기가 읽지 않습니다</div>'] : ''}
        </td>
        <td><span class="badge ${src.source_type === 'TCP_SOCKET' ? 'badge-sftp' : 'badge-gray'}">${info ? info.label : src.source_type}</span></td>
        <td><div class="cell-sub">${where}</div></td>
        <td><div class="cell-mono" title="${src.topic}">${src.topic}</div></td>
        ${[DL.rowControls('rt-', src.source_id, src.enabled, '수신 중')]}
      </tr>`;
    }).join('');
  }

  // ---------------------------------------------------------------- 폼
  function openForm(src) {
    state.editing = src || null;
    state.type = src ? src.source_type : 'TCP_SOCKET';

    $('#rt-modal-title').textContent = src ? '소스 수정' : '소스 등록';
    $('#rt-f-name').value = src ? src.source_name : '';
    $('#rt-f-enabled').checked = src ? src.enabled : true;
    $('#rt-form-error').hidden = true;

    fillTypeSelect();
    DL.fillSelect($('#rt-f-topic'), state.options.topics, src ? src.topic : '',
               '#rt-f-topic-hint', '수신한 줄을 보낼 Kafka 토픽');
    renderConfigFields();

    $('#rt-modal').hidden = false;
    setTimeout(function () { $('#rt-f-name').focus(); }, 60);
  }

  function closeForm() { $('#rt-modal').hidden = true; }

  /** 개발 중(available=false)인 유형은 disabled 로 띄운다 — 목록에는 보이지만 고를 수 없다. */
  function fillTypeSelect() {
    var types = state.options.source_types || [];
    $('#rt-f-type').innerHTML = types.map(function (t) {
      return html`<option value="${t.value}" ${[t.available ? '' : 'disabled']}>${t.label}${t.available ? '' : ' (개발 중)'}</option>`;
    }).join('') || '<option value="">목록을 불러오지 못했습니다</option>';
    $('#rt-f-type').value = state.type;
    syncTypeHint();
  }

  function syncTypeHint() {
    var info = typeInfo(state.type);
    $('#rt-f-type-hint').textContent = info ? info.description : '소스 유형';
  }

  function renderConfigFields() {
    var cfg = (state.editing && state.editing.config) || {};
    var fields = CONFIG_FIELDS[state.type];

    if (!fields) {
      $('#rt-f-config').innerHTML =
        '<p class="hint" style="grid-column:1/-1">이 유형은 아직 개발 중입니다 — 입력 폼이 없습니다.</p>';
      return;
    }

    $('#rt-f-config').innerHTML = fields.map(function (f) {
      var raw = cfg[f.key];
      var value = raw === undefined || raw === null
        ? (state.editing ? '' : (f.def === undefined ? '' : f.def))
        : raw;

      var input = f.select
        ? html`<select id="rt-cfg-${f.key}" class="input select" data-rt-cfg="${f.key}">${
            f.select.map(function (o) {
              return html`<option value="${o.v}" ${[String(value) === o.v ? 'selected' : '']}>${o.t}</option>`;
            })
          }</select>`
        : html`<input id="rt-cfg-${f.key}" class="input" data-rt-cfg="${f.key}"
                 type="${f.type || 'text'}" placeholder="${f.placeholder || ''}"
                 value="${value}" ${[f.required ? 'required' : '']}>`;

      return html`<div class="field" style="${f.full ? 'grid-column:1/-1' : ''}">
        <label class="label" for="rt-cfg-${f.key}">${f.label}</label>
        ${[input]}
        ${f.hint ? [html`<p class="hint">${f.hint}</p>`] : ''}
      </div>`;
    }).join('');
  }

  function buildPayload() {
    var config = {};
    (CONFIG_FIELDS[state.type] || []).forEach(function (f) {
      var el = $('[data-rt-cfg="' + f.key + '"]');
      if (!el) return;
      var raw = String(el.value || '').trim();
      if (!raw) return;   // 빈 값은 아예 보내지 않는다 (fields 는 JSON 계열에서 선택 항목)
      config[f.key] = f.type === 'number' ? Number(raw) : raw;
    });

    return {
      source_name: $('#rt-f-name').value.trim(),
      source_type: state.type,
      topic: $('#rt-f-topic').value.trim(),
      config: config,
      enabled: $('#rt-f-enabled').checked
    };
  }

  function submitForm(e) {
    e.preventDefault();
    var payload = buildPayload();
    var editing = state.editing;
    var req = editing
      ? api('/realtime/' + editing.source_id, { method: 'PUT', body: payload })
      : api('/realtime', { method: 'POST', body: payload });

    $('#rt-save').disabled = true;
    req.then(function () {
      closeForm();
      toast(editing ? '수정했습니다 — 수집기가 곧 반영합니다' : '등록했습니다 — 수집기가 곧 리스너를 엽니다', 'ok');
      return loadAll();
    }).catch(DL.onError(function (err) {
      $('#rt-form-error').textContent = err.message;
      $('#rt-form-error').hidden = false;
    })).finally(function () {
      $('#rt-save').disabled = false;
    });
  }

  // ---------------------------------------------------------------- 액션
  function findSource(id) {
    return state.sources.filter(function (s) { return String(s.source_id) === String(id); })[0];
  }

  function toggleEnabled(id, next, input) {
    var src = findSource(id);
    if (!src) return;
    // PUT 은 전체 교체 — config 를 그대로 되돌려보낸다 ('***' 는 서버가 기존 값 유지로 해석)
    var body = {
      source_name: src.source_name, source_type: src.source_type,
      topic: src.topic, config: src.config, enabled: next
    };
    input.disabled = true;
    api('/realtime/' + id, { method: 'PUT', body: body }).then(function () {
      src.enabled = next;
      renderStats();
      toast((next ? '수신을 켰습니다 — 곧 리스너가 열립니다'
                  : '수신을 껐습니다 — 곧 리스너가 닫힙니다'), 'ok');
    }).catch(function (err) {
      if (err.message !== 'unauthorized') toast(err.message, 'error');
      input.checked = !next;
    }).finally(function () { input.disabled = false; });
  }

  function deleteSource(id) {
    var src = findSource(id);
    if (!src) return;
    DL.confirmDelete('소스를 삭제할까요?',
      '‘' + src.source_name + '’ 이(가) 목록에서 사라지고 수집기가 곧 리스너를 닫습니다 (접속 중인 장비도 끊깁니다).',
      '/realtime/' + id, loadAll);
  }

  // ---------------------------------------------------------------- 이벤트
  $('#rt-refresh').addEventListener('click', function () { loadAll(); });
  $('#rt-new').addEventListener('click', function () { openForm(null); });
  $('#rt-form').addEventListener('submit', submitForm);

  DL.bindSegFilter('#rt-filter', function (value) {
    state.filter = value;
    renderTable();
  });

  $('#rt-tbody').addEventListener('click', function (e) {
    var edit = e.target.closest('[data-rt-edit]');
    if (edit) return openForm(findSource(edit.dataset.rtEdit));
    var del = e.target.closest('[data-rt-del]');
    if (del) return deleteSource(del.dataset.rtDel);
  });

  $('#rt-tbody').addEventListener('change', function (e) {
    var input = e.target.closest('[data-rt-toggle]');
    if (input) toggleEnabled(input.dataset.rtToggle, input.checked, input);
  });

  $('#rt-f-type').addEventListener('change', function () {
    if (this.value === state.type) return;
    state.type = this.value;
    syncTypeHint();
    renderConfigFields();
  });

  document.querySelectorAll('[data-rt-close]').forEach(function (el) {
    el.addEventListener('click', closeForm);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && $('#confirm').hidden && !$('#rt-modal').hidden) closeForm();
  });

  DL.registerPage('realtime', {
    title: '실시간 등록',
    enter: loadAll,
    reset: closeForm
  });
})();

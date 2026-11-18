/* =============================================================================
 * 수집 › 배치 등록 — collect_job CRUD 화면
 * =============================================================================
 * 공통 유틸/인증/라우팅은 core.js(DL) 가 담당한다. 이 파일은 이 화면만 책임진다.
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api, toast = DL.toast, pad = DL.pad;

  // ---------------------------------------------------------------- 상수
  var MASK = '***';

  // 수집 방식별 config 필드 — data_layer_airflow/collector/{sftp,procedure}.py 가 실제로 읽는 키와 1:1
  var CONFIG_FIELDS = {
    SFTP: [
      { key: 'host',        label: '호스트',    placeholder: '192.168.56.200', required: true },
      { key: 'port',        label: '포트',      placeholder: '22', type: 'number', def: 22 },
      { key: 'username',    label: '사용자',    placeholder: 'root', required: true },
      { key: 'password',    label: '패스워드',  type: 'password', secret: true },
      { key: 'remote_path', label: '원격 경로', placeholder: '/jsy/data_test/qm_batches/{date}/batches.csv',
        required: true, full: true, hint: '{date} → 20260728, {hour} → 07 로 실행 시점에 치환됩니다.' }
    ],
    PROCEDURE: [
      { key: 'host',           label: '호스트',       placeholder: '192.168.56.200', required: true },
      { key: 'port',           label: '포트',         placeholder: '5432', type: 'number', def: 5432 },
      { key: 'database',       label: '데이터베이스', placeholder: 'source_db', required: true },
      { key: 'username',       label: '사용자',       placeholder: 'postgres', required: true },
      { key: 'password',       label: '패스워드',     type: 'password', secret: true },
      { key: 'procedure_name', label: '프로시저명',   placeholder: 'get_accounts', required: true },
      { key: 'parameters',     label: '파라미터',     placeholder: '값1, 값2', full: true, list: true,
        hint: '쉼표로 구분해 순서대로 전달됩니다. 없으면 비워두세요.' }
    ]
  };

  // 수집 방식 설명 — 목록은 API(=API 가 허용하는 Literal)가 주고, 문구만 여기서 붙인다
  var COLLECTOR_DESC = {
    SFTP: '원격 서버의 파일을 내려받습니다',
    PROCEDURE: 'DB 저장 프로시저를 실행합니다'
  };

  // ---------------------------------------------------------------- 상태
  var state = {
    jobs: [],
    options: { collector_types: [], processors: [], topics: [] },
    filter: 'all',
    editing: null,      // 수정 중인 job (신규 등록이면 null)
    type: 'SFTP',
    hours: new Set(),
    jsonMode: false,
    extraConfig: {}     // 폼에 필드가 없는 config 키 — PUT 은 전체 교체라 보관해야 안 지워진다
  };

  // 두 수집 방식의 필드를 합친 집합. 여기 없는 키만 '커스텀'으로 보존한다
  // (SFTP→PROCEDURE 로 바꿨을 때 반대편 필드는 보존하지 않고 버려야 하므로)
  var KNOWN_CONFIG_KEYS = (function () {
    var set = {};
    Object.keys(CONFIG_FIELDS).forEach(function (type) {
      CONFIG_FIELDS[type].forEach(function (f) { set[f.key] = true; });
    });
    return set;
  })();

  // 평문 패스워드 점검 카드 + 일괄 암호화 — CDC 화면과 같은 공용 위젯(core.js)
  var security = DL.migrationCard({
    target: 'jobs',
    confirmDesc: '평문으로 저장된 패스워드를 암호문으로 바꿉니다. 수집 동작은 그대로이며, 되돌릴 수 없습니다.',
    reload: function () { return loadAll(); }
  });

  function pickExtraConfig(config) {
    var extra = {};
    Object.keys(config || {}).forEach(function (k) {
      if (!KNOWN_CONFIG_KEYS[k]) extra[k] = config[k];
    });
    return extra;
  }

  // ---------------------------------------------------------------- 목록 로드
  function loadAll() {
    renderSkeleton();
    loadOptions();
    return api('/jobs').then(function (jobs) {
      state.jobs = jobs || [];
      renderStats();
      renderTable();
      return security.check();
    }).catch(DL.onError(function (err) {
      toast(err.message, 'error');
      renderEmpty('불러오지 못했습니다', err.message);
    }));
  }

  /**
   * 폼 선택지(수집 방식/프로세서/토픽) — 파이프라인 선언에서 읽어온다.
   * 실패해도 목록에 기존 값은 남으므로 수정은 계속 가능하다(안내만 뜬다).
   */
  function loadOptions() {
    return api('/jobs/options').then(function (options) {
      state.options = options || state.options;
      renderAirflowLink();
    }).catch(DL.onError(function () {
      state.options = { collector_types: [], processors: [], topics: [] };
      renderAirflowLink();
    }));
  }

  /** AIRFLOW_UI_URL 이 설정된 경우에만 바로가기를 띄운다. */
  function renderAirflowLink() {
    var link = $('#btn-airflow');
    var url = state.options.airflow_url;
    if (url) link.href = url;
    link.hidden = !url;
  }

  // ---------------------------------------------------------------- 렌더링
  function renderStats() {
    var total = state.jobs.length;
    var on = state.jobs.filter(function (j) { return j.enabled; }).length;
    $('#stat-total').textContent = total;
    $('#stat-enabled').textContent = on;
    $('#stat-disabled').textContent = total - on;
    $('#stat-enabled-foot').textContent = total ? '매시 정각 스케줄 대상' : ' ';
  }

  function renderSkeleton() {
    var rows = [];
    for (var i = 0; i < 3; i++) {
      rows.push('<tr>' +
        '<td><div class="skeleton" style="width:130px"></div></td>' +
        '<td><div class="skeleton" style="width:64px"></div></td>' +
        '<td><div class="skeleton" style="width:96px"></div></td>' +
        '<td><div class="skeleton" style="width:170px"></div></td>' +
        '<td><div class="skeleton" style="width:80px"></div></td>' +
        '<td><div class="skeleton" style="width:40px;margin:0 auto"></div></td>' +
        '<td></td></tr>');
    }
    $('#tbody').innerHTML = rows.join('');
  }

  function renderEmpty(title, desc, withCta) {
    $('#tbody').innerHTML = DL.emptyRow(7, '🗂️', title, desc,
      withCta ? ['<button class="btn btn-primary" onclick="document.getElementById(\'btn-new\').click()">배치 등록하기</button>'] : '');
  }

  function visibleJobs() {
    if (state.filter === 'on') return state.jobs.filter(function (j) { return j.enabled; });
    if (state.filter === 'off') return state.jobs.filter(function (j) { return !j.enabled; });
    return state.jobs;
  }

  function renderTable() {
    var jobs = visibleJobs();
    if (!jobs.length) {
      if (!state.jobs.length) renderEmpty('아직 등록된 배치가 없어요', '첫 수집 작업을 등록해 보세요.', true);
      else renderEmpty('조건에 맞는 배치가 없어요', '필터를 바꿔보세요.');
      return;
    }

    $('#tbody').innerHTML = jobs.map(function (job) {
      var cfg = job.config || {};
      var where = cfg.host ? String(cfg.host) + (cfg.port ? ':' + cfg.port : '') : '';
      var badge = job.collector_type === 'SFTP' ? 'badge-sftp'
                : job.collector_type === 'PROCEDURE' ? 'badge-proc' : 'badge-gray';

      return html`<tr>
        <td>
          <div class="cell-name">${job.job_name}</div>
          ${where ? [html`<div class="cell-sub">${where}</div>`] : ''}
        </td>
        <td><span class="badge ${badge}">${job.collector_type}</span></td>
        <td><span class="badge badge-gray">${job.processor_name}</span></td>
        <td><div class="cell-mono" title="${job.topic}">${job.topic}</div></td>
        <td>${[hoursCell(job.run_hours)]}</td>
        ${[DL.rowControls('', job.job_id, job.enabled, '실행 중')]}
      </tr>`;
    }).join('');
  }

  function hoursCell(hours) {
    var list = hours || [];
    if (list.length >= 24) return '<span class="hour-chip">매시간</span>';
    if (!list.length) return '<span class="cell-sub">—</span>';
    var shown = list.slice(0, 6).map(function (h) {
      return html`<span class="hour-chip">${pad(h)}시</span>`;
    });
    if (list.length > 6) shown.push(html`<span class="hour-chip">+${list.length - 6}</span>`);
    return '<div class="hour-chips">' + shown.join('') + '</div>';
  }

  // ---------------------------------------------------------------- 폼
  function openForm(job) {
    state.editing = job || null;
    state.jsonMode = false;
    state.type = job ? (CONFIG_FIELDS[job.collector_type] ? job.collector_type : 'SFTP') : 'SFTP';
    state.hours = new Set(job ? job.run_hours : []);
    state.extraConfig = pickExtraConfig(job && job.config);

    $('#modal-title').textContent = job ? '배치 수정' : '배치 등록';
    $('#f-name').value = job ? job.job_name : '';
    DL.fillSelect($('#f-type'), state.options.collector_types, state.type, null, '');
    DL.fillSelect($('#f-processor'), state.options.processors, job ? job.processor_name : '',
               '#f-processor-hint', '수집 결과를 가공하는 모듈');
    DL.fillSelect($('#f-topic'), state.options.topics, job ? job.topic : '',
               '#f-topic-hint', '가공 결과를 보낼 Kafka 토픽');
    syncTypeHint();
    $('#f-enabled').checked = job ? job.enabled : true;
    $('#f-json-box').hidden = true;
    $('#f-config').hidden = false;
    $('#btn-json').textContent = 'JSON 으로 편집';
    $('#form-error').hidden = true;

    renderConfigFields();
    renderHours();

    $('#modal').hidden = false;
    setTimeout(function () { $('#f-name').focus(); }, 60);
  }

  function closeForm() { $('#modal').hidden = true; }

  /**
   * 선택지 채우기. 목록에 없는 기존 값(레거시/설정에서 빠진 값)은 맨 위에 살려둔다 —
   * 수정하러 열었다가 값이 조용히 다른 걸로 바뀌면 안 되기 때문.
   * 신규 등록이면 빈 항목을 앞에 둬서 required 검증이 '선택 안 함'을 잡아준다.
   */
  function syncTypeHint() {
    var desc = COLLECTOR_DESC[state.type] || '수집 방식';
    if (!(state.options.collector_types || []).length) desc += ' · 목록을 불러오지 못했습니다';
    $('#f-type-hint').textContent = desc;
  }

  function renderConfigFields() {
    var cfg = (state.editing && state.editing.config) || {};
    // 폼 필드가 정의되지 않은 수집 방식(신규 타입 등)은 JSON 편집으로 넘긴다
    var fields = CONFIG_FIELDS[state.type];
    if (!fields) {
      $('#f-config').innerHTML =
        '<p class="hint" style="grid-column:1/-1">이 수집 방식은 입력 폼이 없습니다 — ‘JSON 으로 편집’ 으로 접속 정보를 넣어주세요.</p>';
      return;
    }
    $('#f-config').innerHTML = fields.map(function (f) {
      var raw = cfg[f.key];
      var value = f.list && Array.isArray(raw) ? raw.join(', ')
                : raw === undefined || raw === null ? (state.editing ? '' : (f.def === undefined ? '' : f.def))
                : raw;

      // 패스워드는 서버가 '***' 로 마스킹해 내려준다 → 입력칸은 비우고, 비워두면 기존 값을 유지한다
      var isSecret = !!f.secret;
      var hasExisting = isSecret && !!raw;
      if (isSecret) value = '';

      // 패스워드는 신규 등록일 때만 필수(수정 시에는 비워두면 기존 값 유지)
      var isRequired = isSecret ? !state.editing : !!f.required;

      var hint = f.hint ? html`<p class="hint">${f.hint}</p>`
               : hasExisting ? '<p class="hint">변경하지 않으려면 비워두세요.</p>'
               : '';

      return html`<div class="field" style="${f.full ? 'grid-column:1/-1' : ''}">
        <label class="label" for="cfg-${f.key}">${f.label}</label>
        <input id="cfg-${f.key}" class="input" data-cfg="${f.key}"
               type="${f.type || 'text'}"
               placeholder="${hasExisting ? '변경하려면 새 패스워드 입력' : (f.placeholder || '')}"
               value="${value}" ${[isRequired ? 'required' : '']}>
        ${[hint]}
      </div>`;
    }).join('');
    syncConfigDisabled();
  }

  /**
   * 숨겨진 required 입력은 브라우저 폼 검증을 통과할 수 없어 저장 자체가 막힌다.
   * JSON 모드에서는 폼 필드를 disabled 로 만들어 검증 대상에서 빼준다.
   */
  function syncConfigDisabled() {
    $('#f-config').querySelectorAll('input').forEach(function (input) {
      input.disabled = state.jsonMode;
    });
  }

  function renderHours() {
    var cells = [];
    for (var h = 0; h < 24; h++) {
      cells.push(html`<button type="button" class="hour-btn ${state.hours.has(h) ? 'is-on' : ''}" data-hour="${h}">${pad(h)}</button>`);
    }
    $('#f-hours').innerHTML = cells.join('');
    $('#hours-count').textContent = state.hours.size;
  }

  /**
   * 폼 → API 요청 본문. 실패 시 Error 를 던진다.
   * ⚠️ 실행 시각 검사는 여기서 하지 않는다 — JSON 모드 전환이 config 스냅샷을 위해
   *    이 함수를 호출하므로, 시각 미선택 때문에 던지면 입력값이 날아간다. 검사는 submitForm 에서.
   */
  function buildPayload() {
    var config;
    if (state.jsonMode) {
      try {
        config = JSON.parse($('#f-json').value || '{}');
      } catch (e) {
        throw new Error('JSON 형식이 올바르지 않습니다: ' + e.message);
      }
      if (config === null || typeof config !== 'object' || Array.isArray(config)) {
        throw new Error('접속 정보는 { } 형태의 객체여야 합니다.');
      }
    } else {
      // 폼에 없는 커스텀 키를 먼저 깔고 그 위에 폼 값을 덮는다
      // (PUT 은 전체 교체라 이걸 안 하면 JSON 모드로 넣은 키가 조용히 삭제된다)
      config = {};
      Object.keys(state.extraConfig).forEach(function (k) { config[k] = state.extraConfig[k]; });

      var existing = (state.editing && state.editing.config) || {};
      (CONFIG_FIELDS[state.type] || []).forEach(function (f) {
        var input = $('[data-cfg="' + f.key + '"]');
        if (!input) return;
        var raw = input.value.trim();

        if (f.secret) {
          // 비워두면: 기존 값이 있을 때만 '***'(유지) 전송, 신규면 아예 보내지 않음
          if (raw) config[f.key] = raw;
          else if (existing[f.key]) config[f.key] = MASK;
          return;
        }
        if (f.list) {
          var items = raw ? raw.split(',').map(function (s) { return s.trim(); }).filter(Boolean) : [];
          config[f.key] = items;
          return;
        }
        if (!raw) return;
        config[f.key] = f.type === 'number' ? Number(raw) : raw;
      });
    }

    return {
      job_name: $('#f-name').value.trim(),
      collector_type: state.type,
      processor_name: $('#f-processor').value.trim(),
      topic: $('#f-topic').value.trim(),
      config: config,
      enabled: $('#f-enabled').checked,
      run_hours: Array.from(state.hours).sort(function (a, b) { return a - b; })
    };
  }

  function submitForm(e) {
    e.preventDefault();
    var payload;
    try {
      // 실행 시각 검사는 저장 시점에만 — buildPayload 는 JSON 모드 전환에서도 호출된다
      if (!state.hours.size) throw new Error('실행 시각을 1개 이상 선택해주세요.');
      payload = buildPayload();
    } catch (err) {
      $('#form-error').textContent = err.message;
      $('#form-error').hidden = false;
      return;
    }

    var editing = state.editing;
    var req = editing
      ? api('/jobs/' + editing.job_id, { method: 'PUT', body: payload })
      : api('/jobs', { method: 'POST', body: payload });

    $('#btn-save').disabled = true;
    req.then(function () {
      closeForm();
      toast(editing ? '수정했습니다' : '배치를 등록했습니다', 'ok');
      return loadAll();
    }).catch(DL.onError(function (err) {
      $('#form-error').textContent = err.message;
      $('#form-error').hidden = false;
    })).finally(function () {
      $('#btn-save').disabled = false;
    });
  }

  // ---------------------------------------------------------------- 액션
  function findJob(id) {
    return state.jobs.filter(function (j) { return String(j.job_id) === String(id); })[0];
  }

  function toggleEnabled(id, next, input) {
    var job = findJob(id);
    if (!job) return;
    // PUT 은 전체 교체 — 서버가 '***' 를 '기존 패스워드 유지'로 해석하므로 그대로 되돌려보내면 된다
    var body = {
      job_name: job.job_name, collector_type: job.collector_type,
      processor_name: job.processor_name, topic: job.topic,
      config: job.config, enabled: next, run_hours: job.run_hours
    };
    input.disabled = true;
    api('/jobs/' + id, { method: 'PUT', body: body }).then(function () {
      job.enabled = next;
      renderStats();
      toast(next ? '실행을 시작합니다' : '실행을 중지했습니다', 'ok');
    }).catch(function (err) {
      if (err.message !== 'unauthorized') toast(err.message, 'error');
      input.checked = !next;
    }).finally(function () { input.disabled = false; });
  }

  function deleteJob(id) {
    var job = findJob(id);
    if (!job) return;
    DL.confirmDelete('배치를 삭제할까요?',
      '‘' + job.job_name + '’ 이(가) 목록에서 사라지고 더 이상 실행되지 않습니다.',
      '/jobs/' + id, loadAll);
  }

  // ---------------------------------------------------------------- 이벤트 바인딩
  $('#btn-refresh').addEventListener('click', function () { loadAll(); });
  $('#btn-new').addEventListener('click', function () { openForm(null); });
  $('#btn-migrate').addEventListener('click', security.run);
  $('#job-form').addEventListener('submit', submitForm);

  DL.bindSegFilter('#filter', function (value) {
    state.filter = value;
    renderTable();
  });

  $('#tbody').addEventListener('click', function (e) {
    var edit = e.target.closest('[data-edit]');
    if (edit) return openForm(findJob(edit.dataset.edit));
    var del = e.target.closest('[data-del]');
    if (del) return deleteJob(del.dataset.del);
  });

  $('#tbody').addEventListener('change', function (e) {
    var input = e.target.closest('[data-toggle]');
    if (input) toggleEnabled(input.dataset.toggle, input.checked, input);
  });

  $('#f-type').addEventListener('change', function () {
    if (this.value === state.type) return;
    state.type = this.value;
    syncTypeHint();
    renderConfigFields();   // 수집 방식마다 접속 정보 필드가 다르다
  });

  $('#f-hours').addEventListener('click', function (e) {
    var btn = e.target.closest('[data-hour]');
    if (!btn) return;
    var h = Number(btn.dataset.hour);
    if (state.hours.has(h)) state.hours.delete(h); else state.hours.add(h);
    btn.classList.toggle('is-on');
    $('#hours-count').textContent = state.hours.size;
  });

  document.querySelectorAll('[data-hours]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var mode = btn.dataset.hours;
      state.hours = new Set();
      if (mode === 'all') for (var i = 0; i < 24; i++) state.hours.add(i);
      if (mode === 'work') for (var j = 9; j <= 18; j++) state.hours.add(j);
      renderHours();
    });
  });

  $('#btn-json').addEventListener('click', function () {
    if (!state.jsonMode) {
      // 폼 → JSON: 지금까지 입력한 값을 그대로 옮긴다
      $('#f-json').value = JSON.stringify(buildPayload().config, null, 2);
      state.jsonMode = true;
      $('#f-config').hidden = true;
      $('#f-json-box').hidden = false;
      this.textContent = '폼으로 편집';
    } else {
      // JSON → 폼: 편집한 JSON 을 폼에 되돌려 넣는다.
      // 이 동기화가 없으면 저장 시 폼의 옛 값이 쓰여 JSON 수정분이 조용히 사라진다.
      var parsed;
      try {
        parsed = JSON.parse($('#f-json').value || '{}');
      } catch (err) {
        $('#form-error').textContent = 'JSON 형식이 올바르지 않습니다: ' + err.message;
        $('#form-error').hidden = false;
        return;   // 잘못된 JSON 이면 모드 전환 자체를 막는다
      }
      if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
        $('#form-error').textContent = '접속 정보는 { } 형태의 객체여야 합니다.';
        $('#form-error').hidden = false;
        return;
      }
      $('#form-error').hidden = true;

      state.extraConfig = pickExtraConfig(parsed);
      (CONFIG_FIELDS[state.type] || []).forEach(function (f) {
        var input = $('[data-cfg="' + f.key + '"]');
        if (!input) return;
        var v = parsed[f.key];
        if (v === undefined || v === null) { input.value = ''; return; }
        // 마스크는 '기존 값 유지' 신호이므로 입력칸은 비워둔다 (buildPayload 가 다시 MASK 로 보냄)
        if (f.secret && v === MASK) { input.value = ''; return; }
        input.value = f.list && Array.isArray(v) ? v.join(', ') : v;
      });

      state.jsonMode = false;
      $('#f-json-box').hidden = true;
      $('#f-config').hidden = false;
      this.textContent = 'JSON 으로 편집';
    }
    syncConfigDisabled();
  });

  document.querySelectorAll('[data-close]').forEach(function (el) {
    el.addEventListener('click', closeForm);
  });
  document.addEventListener('keydown', function (e) {
    // 확인 모달이 떠 있으면 그쪽을 먼저 닫는다 (core.js 가 처리) → 여기서는 양보
    if (e.key === 'Escape' && $('#confirm').hidden && !$('#modal').hidden) closeForm();
  });

  DL.registerPage('jobs', {
    title: '배치 등록',
    enter: loadAll,
    reset: closeForm
  });
})();

/* =============================================================================
 * 수집 › CDC 등록 — Debezium 커넥터 등록 화면
 * =============================================================================
 * TCP 소켓(page_realtime.js)과 다른 점은 반영 경로다: TCP 는 수집기가 DB 를 주기적으로
 * 재조회해 리스너를 맞추지만, CDC 는 서버(routers/cdc.py)가 Kafka Connect REST 를
 * 그 자리에서 부른다 → 상태를 끄거나 삭제하면 커넥터도 함께 사라진다.
 *
 * 입력이 폼이 아니라 JSON 통짜인 이유 — 커넥터 옵션이 DB 종류마다 다르고 수십 개라
 * 폼으로 좁히면 옵션이 늘 때마다 화면을 고쳐야 한다. 검증은 Connect 가 해준다.
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api, toast = DL.toast;

  var state = { sources: [], editing: null, connect: null };

  // 평문 database.password 점검 카드 + 일괄 암호화 — 배치 화면과 같은 공용 위젯(core.js)
  var security = DL.migrationCard({
    target: 'cdc',
    idPrefix: 'cdc-',
    confirmDesc: '평문으로 저장된 database.password 를 암호문으로 바꿉니다. 커넥터 동작은 그대로이며, 되돌릴 수 없습니다.',
    reload: function () { return loadAll(); }
  });

  // ---------------------------------------------------------------- 로드
  function loadAll() {
    loadConnect();
    return api('/cdc').then(function (rows) {
      state.sources = rows || [];
      renderStats();
      renderTable();
      return security.check();
    }).catch(DL.onError(function (err) {
      toast(err.message, 'error');
      renderEmpty('불러오지 못했습니다', err.message);
    }));
  }

  /**
   * Connect 도달 여부 — 목록의 '수집 중'은 서버가 Connect 를 읽어 판정한다.
   * 못 읽었으면 DB 에 남은 마지막 값이 보이는 것이므로 그 사실을 알려야 한다.
   */
  function loadConnect() {
    return api('/cdc/connect').then(function (status) {
      state.connect = status || null;
      renderConnect();
    }).catch(DL.onError(function () {
      state.connect = null;
      renderConnect();
    }));
  }

  function renderConnect() {
    var c = state.connect;
    var meta = $('#cdc-connect-meta');
    var alertBox = $('#cdc-alert');

    if (c && c.ok) {
      meta.textContent = 'Kafka Connect 에 ' + c.count + '개 떠 있음';
      alertBox.hidden = true;
      return;
    }
    meta.textContent = '';
    if (c && c.error) $('#cdc-alert-desc').textContent = c.error;
    alertBox.hidden = false;
  }

  // ---------------------------------------------------------------- 렌더링
  function renderStats() {
    var total = state.sources.length;
    var on = state.sources.filter(function (s) { return s.enabled; }).length;
    $('#cdc-stat-total').textContent = total;
    $('#cdc-stat-enabled').textContent = on;
    $('#cdc-stat-disabled').textContent = total - on;
  }

  function renderEmpty(title, desc, withCta) {
    $('#cdc-tbody').innerHTML = DL.emptyRow(5, '🔄', title, desc,
      withCta ? ['<button class="btn btn-primary" onclick="document.getElementById(\'cdc-new\').click()">커넥터 등록하기</button>'] : '');
  }

  function renderTable() {
    if (!state.sources.length) {
      renderEmpty('아직 등록된 CDC 커넥터가 없어요',
                  '소스 DB 의 변경을 실시간으로 받아올 커넥터를 등록해 보세요.', true);
      return;
    }

    $('#cdc-tbody').innerHTML = state.sources.map(function (src) {
      var cfg = src.config || {};
      // DB 이름은 뺐다 — 담기는 키가 커넥터 종류마다 달라(dbname / names / include.list /
      // pdb.name) 일관되게 보여줄 수 없고, 어차피 '감시 테이블' 칸이 대상을 말해준다.
      var where = (cfg['database.hostname'] || '—') + ':' + (cfg['database.port'] || '—');

      return html`<tr>
        <td>
          <div class="cell-name">${src.source_name}</div>
          <div class="cell-sub">${where}</div>
        </td>
        <td><div class="cell-mono">${cfg['table.include.list'] || '—'}</div></td>
        <td><div class="cell-mono" title="${src.topic}">${src.topic}</div></td>
        ${[DL.rowControls('cdc-', src.source_id, src.enabled, '수집 중')]}
      </tr>`;
    }).join('');
  }

  // ---------------------------------------------------------------- 폼
  function openForm(src) {
    state.editing = src || null;
    $('#cdc-modal-title').textContent = src ? '커넥터 수정' : 'CDC 등록';
    $('#cdc-f-name').value = src ? src.source_name : '';
    // 수정 시 database.password 는 '***' 로 내려온다 — 그대로 두면 서버가 기존 값을 유지한다
    $('#cdc-f-json').value = src ? JSON.stringify(src.config, null, 2) : '';
    $('#cdc-f-enabled').checked = src ? src.enabled : true;
    $('#cdc-form-error').hidden = true;
    $('#cdc-modal').hidden = false;
    setTimeout(function () { $('#cdc-f-name').focus(); }, 60);
  }

  function closeForm() { $('#cdc-modal').hidden = true; closeExample(); }

  function showError(message) {
    $('#cdc-form-error').textContent = message;
    $('#cdc-form-error').hidden = false;
  }

  function submitForm(e) {
    e.preventDefault();

    var connector;
    try {
      connector = JSON.parse($('#cdc-f-json').value || '');
    } catch (err) {
      // 문법 오류는 서버까지 보내지 않는다 — 여기서 잡아야 위치를 알려줄 수 있다
      return showError('JSON 문법 오류 — ' + err.message);
    }

    var editing = state.editing;
    var body = {
      source_name: $('#cdc-f-name').value.trim(),
      connector: connector,
      enabled: $('#cdc-f-enabled').checked
    };
    var req = editing
      ? api('/cdc/' + editing.source_id, { method: 'PUT', body: body })
      : api('/cdc', { method: 'POST', body: body });

    $('#cdc-save').disabled = true;
    req.then(function () {
      closeForm();
      toast(body.enabled ? '등록했습니다 — 커넥터가 바로 뜹니다' : '저장했습니다 — 커넥터는 등록하지 않았습니다', 'ok');
      return loadAll();
    }).catch(DL.onError(function (err) {
      showError(err.message);
    })).finally(function () {
      $('#cdc-save').disabled = false;
    });
  }

  // ---------------------------------------------------------------- 예시 모달
  function openExample() { $('#cdc-ex-modal').hidden = false; }
  function closeExample() { $('#cdc-ex-modal').hidden = true; }

  function fillExample() {
    $('#cdc-f-json').value = $('#cdc-ex-json').textContent;
    closeExample();
    $('#cdc-f-json').focus();
  }

  // ---------------------------------------------------------------- 액션
  function findSource(id) {
    return state.sources.filter(function (s) { return String(s.source_id) === String(id); })[0];
  }

  /** 끄면 커넥터가 해제되고 켜면 다시 등록된다 — 목록 행은 그대로 남는다. */
  function toggleEnabled(id, next, input) {
    var src = findSource(id);
    if (!src) return;
    input.disabled = true;
    api('/cdc/' + id, {
      method: 'PUT',
      body: { source_name: src.source_name, connector: src.config, enabled: next }
    }).then(function () {
      src.enabled = next;
      renderStats();
      toast(next ? '커넥터를 등록했습니다' : '커넥터를 해제했습니다', 'ok');
    }).catch(function (err) {
      if (err.message !== 'unauthorized') toast(err.message, 'error');
      input.checked = !next;
    }).finally(function () { input.disabled = false; });
  }

  function deleteSource(id) {
    var src = findSource(id);
    if (!src) return;
    DL.confirmDelete('커넥터를 삭제할까요?',
      '‘' + src.source_name + '’ 이(가) 목록과 Kafka Connect 에서 함께 사라집니다. 소스 DB 의 복제 슬롯은 남으니 필요하면 따로 정리하세요.',
      '/cdc/' + id, loadAll);
  }

  /**
   * 저장된 암호문만 바꾼다 — Connect 는 등록 시점의 config 를 따로 들고 돌기 때문에
   * 떠 있는 커넥터는 건드리지 않는다(재등록 불필요).
   */
  // ---------------------------------------------------------------- 이벤트
  $('#cdc-refresh').addEventListener('click', function () { loadAll(); });
  $('#cdc-new').addEventListener('click', function () { openForm(null); });
  $('#cdc-btn-migrate').addEventListener('click', security.run);
  $('#cdc-form').addEventListener('submit', submitForm);
  $('#cdc-example').addEventListener('click', openExample);
  $('#cdc-ex-fill').addEventListener('click', fillExample);

  $('#cdc-tbody').addEventListener('click', function (e) {
    var edit = e.target.closest('[data-cdc-edit]');
    if (edit) return openForm(findSource(edit.dataset.cdcEdit));
    var del = e.target.closest('[data-cdc-del]');
    if (del) return deleteSource(del.dataset.cdcDel);
  });

  $('#cdc-tbody').addEventListener('change', function (e) {
    var input = e.target.closest('[data-cdc-toggle]');
    if (input) toggleEnabled(input.dataset.cdcToggle, input.checked, input);
  });

  document.querySelectorAll('[data-cdc-close]').forEach(function (el) {
    el.addEventListener('click', closeForm);
  });
  document.querySelectorAll('[data-cdc-ex-close]').forEach(function (el) {
    el.addEventListener('click', closeExample);
  });

  // Esc — 위에 떠 있는 것부터 닫는다 (확인 모달은 core.js 가 먼저 처리한다)
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || !$('#confirm').hidden) return;
    if (!$('#cdc-ex-modal').hidden) return closeExample();
    if (!$('#cdc-modal').hidden) closeForm();
  });

  DL.registerPage('cdc', {
    title: 'CDC 등록',
    enter: loadAll,
    reset: closeForm
  });
})();

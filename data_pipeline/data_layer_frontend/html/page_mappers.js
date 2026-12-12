/* =============================================================================
 * 처리 › 매퍼 엔진 → 토픽별 매퍼 ON/OFF
 * =============================================================================
 * 토글 = 매퍼 Deployment 의 replicas 0 / 1 (서버 routers/mappers.py).
 * 등록 / 수정 / 삭제가 없어서 목록 행은 DL.rowControls 대신 스위치 칸만 그린다.
 * 토글은 설정(replicas)이고 상태 글씨는 실제 파드다 → 기동 / 종료는 시간이 걸려서
 * 전환 중인 매퍼가 있으면 POLL_MS 마다 다시 읽는다 (다른 화면으로 가면 멈춤).
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api, toast = DL.toast;

  var POLL_MS = 3000;

  var state = {
    mappers: [],
    filter: 'all',
    timer: null
  };

  /** 설정과 실제 파드가 아직 안 맞음 → ON 인데 Ready 부족 / OFF 인데 파드가 남아 배치 마무리 중 */
  function settling(m) {
    return m.enabled ? m.ready < m.replicas : m.pods > 0;
  }

  function phaseText(m) {
    if (m.enabled) return settling(m) ? '기동 중 (Ready 대기)' : '처리 중';
    return settling(m) ? '종료 중 (지금 배치 마무리)' : '중지됨';
  }

  // ---------------------------------------------------------------- 로드
  function loadAll() {
    clearTimeout(state.timer);
    return api('/mappers').then(function (list) {
      state.mappers = list || [];
      renderStats();
      renderTable();
      schedulePoll();
    }).catch(DL.onError(function (err) {
      toast(err.message, 'error');
      renderEmpty('불러오지 못했습니다', err.message);
    }));
  }

  function schedulePoll() {
    if (!state.mappers.some(settling)) return;
    state.timer = setTimeout(function () {
      // 다른 화면으로 갔으면 멈춘다 (route() 가 section 을 hidden 으로 바꾼다)
      if (!$('[data-page="mappers"]').hidden) loadAll();
    }, POLL_MS);
  }

  // ---------------------------------------------------------------- 렌더링
  function renderStats() {
    var total = state.mappers.length;
    var on = state.mappers.filter(function (m) { return m.enabled; }).length;

    $('#mp-stat-total').textContent = total;
    $('#mp-stat-on').textContent = on;
    $('#mp-stat-off').textContent = total - on;
    $('#mp-stat-settling').textContent = state.mappers.filter(settling).length;
  }

  function renderEmpty(title, desc) {
    $('#mp-tbody').innerHTML = DL.emptyRow(4, '🔀', title, desc);
  }

  function visibleMappers() {
    if (state.filter === 'on') return state.mappers.filter(function (m) { return m.enabled; });
    if (state.filter === 'off') return state.mappers.filter(function (m) { return !m.enabled; });
    return state.mappers;
  }

  function renderTable() {
    var list = visibleMappers();
    if (!list.length) {
      if (!state.mappers.length) renderEmpty('매퍼가 없어요', '307-pipeline 의 mapper.modules 로 배포된 매퍼가 여기 보입니다.');
      else renderEmpty('조건에 맞는 매퍼가 없어요', '필터를 바꿔보세요.');
      return;
    }

    $('#mp-tbody').innerHTML = list.map(function (m) {
      return html`<tr>
        <td>
          <div class="cell-name">${m.module}</div>
          <div class="cell-sub">${m.deployment}</div>
        </td>
        <td><div class="cell-mono" title="${m.topic || ''}">${m.topic || '–'}</div></td>
        <td>
          <div class="cell-sub ${settling(m) ? 'is-warn' : ''}">${phaseText(m)}</div>
          <div class="cell-sub">Ready ${m.ready}/${m.replicas}</div>
        </td>
        <td class="ta-c">
          <label class="switch switch-sm" title="${m.enabled ? '처리 중' : '중지됨'}">
            <input type="checkbox" data-mp-toggle="${m.module}" ${m.enabled ? 'checked' : ''}>
            <span class="switch-track"><span class="switch-thumb"></span></span>
          </label>
        </td>
      </tr>`;
    }).join('');
  }

  // ---------------------------------------------------------------- 액션
  function toggleMapper(module, next, input) {
    input.disabled = true;
    api('/mappers/' + encodeURIComponent(module), { method: 'PUT', body: { enabled: next } }).then(function () {
      toast(next ? '매퍼를 켰습니다 — 멈춘 곳부터 이어서 처리합니다'
                 : '매퍼를 껐습니다 — 지금 배치를 마무리하고 멈춥니다', 'ok');
      return loadAll();
    }).catch(function (err) {
      if (err.message !== 'unauthorized') toast(err.message, 'error');
      input.checked = !next;
    }).finally(function () { input.disabled = false; });
  }

  // ---------------------------------------------------------------- 이벤트
  $('#mp-refresh').addEventListener('click', function () { loadAll(); });

  DL.bindSegFilter('#mp-filter', function (value) {
    state.filter = value;
    renderTable();
  });

  $('#mp-tbody').addEventListener('change', function (e) {
    var input = e.target.closest('[data-mp-toggle]');
    if (input) toggleMapper(input.dataset.mpToggle, input.checked, input);
  });

  DL.registerPage('mappers', {
    title: '매퍼 엔진',
    enter: loadAll,
    reset: function () { clearTimeout(state.timer); }
  });
})();

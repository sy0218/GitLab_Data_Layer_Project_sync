/* =============================================================================
 * 데이터 모니터링 › Grafana 대시보드
 * =============================================================================
 * 대시보드 '목록'만 data-layer-api(/api/monitoring/dashboards)가 대신 읽어준다
 * — 브라우저가 Grafana(:3000)를 직접 부르면 다른 출처라 CORS 에 막히기 때문.
 * 대시보드 '본문'은 프록시하지 않고 iframe 이 Grafana 를 그대로 띄운다
 * (그래야 Grafana 의 편집·저장 기능이 손대지 않고 그대로 동작한다).
 *
 * 보기 = ?kiosk (Grafana 자체 메뉴/헤더를 숨겨 이 화면 안에 얹힌 것처럼 보이게)
 * 편집 = kiosk 없이 (Grafana 편집 UI 를 그대로 노출)
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api;

  var state = {
    base: '',     // Grafana 주소 (브라우저가 직접 접속)
    items: [],
    uid: null,
    mode: 'view'  // 'view' | 'edit'
  };

  function find(uid) {
    return state.items.filter(function (i) { return i.uid === uid; })[0];
  }

  /** Grafana 가 준 상대경로(/d/<uid>/<slug>)에 모드에 맞는 쿼리를 붙인다. */
  function frameUrl(item) {
    return state.base + item.url + (state.mode === 'view' ? '?kiosk' : '');
  }

  function showError(message) {
    $('#m-error').textContent = message;
    $('#m-error').hidden = false;
    $('#m-frame').hidden = true;
  }

  // ---------------------------------------------------------------- 로드
  function load() {
    api('/monitoring/dashboards').then(function (data) {
      state.base = data.grafana_url || '';
      state.items = data.items || [];
      renderTabs();
      if (!state.items.length) {
        showError('Grafana 에 대시보드가 없습니다.');
        return;
      }
      // 이전 선택이 살아 있으면 유지, 없으면 첫 번째를 연다
      open(find(state.uid) ? state.uid : state.items[0].uid);
    }, DL.onError(function (err) {
      state.items = [];
      renderTabs();
      showError(err.message);
    }));
  }

  function renderTabs() {
    $('#m-tabs').hidden = !state.items.length;   // 빈 회색 알약이 남지 않게
    $('#m-tabs').innerHTML = state.items.map(function (i) {
      return html`<button type="button" class="seg-btn ${i.uid === state.uid ? 'is-active' : ''}"
                          data-uid="${i.uid}">${i.title}</button>`;
    }).join('');
  }

  function open(uid) {
    var item = find(uid);
    if (!item) return;
    state.uid = uid;
    renderTabs();

    $('#m-error').hidden = true;
    $('#m-frame').src = frameUrl(item);
    $('#m-frame').hidden = false;
    $('#m-open').href = state.base + item.url;
    $('#m-open').hidden = false;
  }

  function setMode(mode) {
    state.mode = mode;
    document.querySelectorAll('#m-view, #m-edit').forEach(function (b) {
      b.classList.toggle('is-active', b.dataset.mode === mode);
    });
    if (state.uid) open(state.uid);
  }

  // ---------------------------------------------------------------- 이벤트
  $('#m-tabs').addEventListener('click', function (e) {
    var btn = e.target.closest('[data-uid]');
    if (btn && btn.dataset.uid !== state.uid) open(btn.dataset.uid);
  });
  $('#m-view').addEventListener('click', function () { setMode('view'); });
  $('#m-edit').addEventListener('click', function () { setMode('edit'); });
  $('#m-refresh').addEventListener('click', load);

  DL.registerPage('monitoring', {
    title: '데이터 모니터링',
    enter: load,
    // 화면을 잠글 때 iframe 도 비운다 (로그아웃 후 Grafana 가 남아 보이지 않도록)
    reset: function () {
      state.uid = null;
      $('#m-frame').removeAttribute('src');
      $('#m-frame').hidden = true;
      $('#m-open').hidden = true;
    }
  });
})();

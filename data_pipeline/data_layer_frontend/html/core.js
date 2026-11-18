/* =============================================================================
 * Data Layer Frontend — 공통 셸 (인증 게이트 / API / 라우팅)
 * =============================================================================
 * API 와 화면을 같은 프로세스(data-layer-api)가 같은 출처로 서빙한다 → CORS 없음.
 * X-API-Key 는 브라우저가 직접 실어 보낸다.
 *
 * 화면(페이지) 추가 방법
 *   1) page_<id>.js 를 만들고 마지막에 DL.registerPage('<id>', { title, enter, reset }) 호출
 *   2) index.html 에 <section class="page" data-page="<id>"> 와 <a data-nav="<id>" href="#/<id>"> 추가
 *   3) index.html 스크립트 목록에 <script src="page_<id>.js"> 를 app.js 앞에 추가
 * ========================================================================== */

'use strict';

var DL = (function () {

  var KEY_STORAGE = 'dl.apiKey';
  var TITLE = 'Data Layer';

  var apiKey = null;
  var pages = {};        // id -> { title, enter, reset }
  var order = [];        // 등록 순서 — 첫 번째가 기본 화면
  var confirmFn = null;  // 확인 모달의 '확인' 동작 (화면들이 공유)

  // ---------------------------------------------------------------- 유틸
  function $(sel) { return document.querySelector(sel); }

  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /** 태그드 템플릿 — 보간값은 항상 이스케이프. 배열은 '이미 안전한 조각'으로 보고 그대로 잇는다. */
  function html(strings) {
    var vals = Array.prototype.slice.call(arguments, 1);
    return strings.reduce(function (out, s, i) {
      if (i === 0) return s;
      var v = vals[i - 1];
      return out + (Array.isArray(v) ? v.join('') : esc(v)) + s;
    }, '');
  }

  function pad(n) { return String(n).padStart(2, '0'); }

  /** 숫자 천단위 구분. null/undefined 는 '–' (조회 실패와 0 을 구분해야 한다). */
  function num(n) {
    return n === null || n === undefined ? '–' : Number(n).toLocaleString('ko-KR');
  }

  function toast(message, kind) {
    var el = document.createElement('div');
    el.className = 'toast' + (kind ? ' is-' + kind : '');
    el.textContent = message;
    $('#toasts').appendChild(el);
    setTimeout(function () { el.remove(); }, 3200);
  }

  /** 빈 상태 행 — 페이지 테이블 공용.
   *  ctaHtml 은 반드시 '배열'로 넘긴다(html 태그드 템플릿은 배열만 raw 로 잇고
   *  문자열은 esc() 하므로, 문자열로 넘기면 버튼 태그가 그대로 보인다). */
  function emptyRow(colspan, emoji, title, desc, ctaHtml) {
    return html`<tr><td colspan="${colspan}">
      <div class="empty">
        <div class="empty-emoji">${emoji}</div>
        <p class="empty-title">${title}</p>
        <p class="empty-desc">${desc}</p>
        ${ctaHtml || ''}
      </div>
    </td></tr>`;
  }

  /** 목록 행의 오른쪽 두 칸 — 상태 토글 스위치 + 수정/삭제 아이콘.
   *  배치/실시간/CDC 세 목록이 SVG path 까지 같은 마크업을 쓴다.
   *  화면마다 다른 건 data-* 접두(이벤트 위임 선택자와 짝) 와 켜짐 문구뿐이다.
   *  ⚠ 호출부는 `${[DL.rowControls(...)]}` 처럼 배열로 넘긴다 — 문자열로 넘기면 태그가 이스케이프된다. */
  function rowControls(prefix, id, enabled, onLabel) {
    var p = prefix || '';
    return html`<td class="ta-c">
          <label class="switch switch-sm" title="${enabled ? onLabel : '중지됨'}">
            <input type="checkbox" data-${p}toggle="${id}" ${enabled ? 'checked' : ''}>
            <span class="switch-track"><span class="switch-thumb"></span></span>
          </label>
        </td>
        <td>
          <div class="row-actions">
            <button class="icon-btn" data-${p}edit="${id}" aria-label="수정" title="수정">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>
            </button>
            <button class="icon-btn is-danger" data-${p}del="${id}" aria-label="삭제" title="삭제">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/></svg>
            </button>
          </div>
        </td>`;
  }

  /** 세그먼트 필터(전체/실행중/중지) 클릭 위임 — 누른 버튼만 is-active 로 바꾸고 콜백. */
  function bindSegFilter(sel, onPick) {
    $(sel).addEventListener('click', function (e) {
      var btn = e.target.closest('.seg-btn');
      if (!btn) return;
      Array.prototype.forEach.call(this.children, function (b) {
        b.classList.toggle('is-active', b === btn);
      });
      onPick(btn.dataset.filter);
    });
  }

  /** 삭제 확인 → DELETE → 토스트 → 재조회. 세 목록 화면의 꼬리가 동일해서 여기 모은다. */
  function confirmDelete(title, desc, path, reload) {
    confirmAsk(title, desc, '삭제', true, function () {
      confirmClose();
      api(path, { method: 'DELETE' }).then(function () {
        toast('삭제했습니다', 'ok');
        return reload();
      }).catch(onError(function (err) { toast(err.message, 'error'); }));
    });
  }

  /** api() 가 401 에서 던지는 sentinel 은 삼키고, 그 외 에러만 fn 에 넘긴다.
   *  (401 은 이미 lockOut 이 화면을 잠갔으므로 토스트를 더 띄우지 않는다) */
  function onError(fn) {
    return function (err) {
      if (err && err.message === 'unauthorized') return;
      fn(err);
    };
  }

  /** <select> 채우기 — 목록은 API 가 주고 현재 값은 기존 row 에서 온다.
   *  목록에 없는 현재 값도 보존해 남겨 둔다(옵션에서 지우면 저장 시 값이 조용히 바뀐다).
   *  배치(page_jobs)/실시간(page_realtime) 등록 폼이 같은 규칙을 쓴다. */
  function fillSelect(select, values, current, hintSel, baseHint) {
    var list = values || [];
    var opts = list.map(function (v) { return html`<option value="${v}">${v}</option>`; });
    var note = '';

    if (current && list.indexOf(current) < 0) {
      opts.unshift(html`<option value="${current}">${current} (목록에 없음)</option>`);
      note = ' · 현재 값은 목록에 없습니다';
    }
    if (!current) opts.unshift('<option value="">선택하세요</option>');
    if (!list.length) note = ' · 목록을 불러오지 못했습니다';

    select.innerHTML = opts.join('');
    select.value = current || '';
    if (hintSel) $(hintSel).textContent = baseHint + note;
  }

  // ---------------------------------------------------------------- API
  function api(path, options) {
    var opts = options || {};
    var headers = { 'X-API-Key': apiKey };
    if (opts.body !== undefined) headers['Content-Type'] = 'application/json';

    return fetch('/api' + path, {
      method: opts.method || 'GET',
      headers: headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body)
    }).then(function (res) {
      if (res.status === 401) {
        lockOut('API 키가 올바르지 않습니다.');
        throw new Error('unauthorized');
      }
      if (res.status === 204) return null;
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(readError(data, res.status));
        return data;
      }, function () {
        if (!res.ok) throw new Error('요청 실패 (HTTP ' + res.status + ')');
        return null;
      });
    });
  }

  /** FastAPI 의 detail 은 문자열이거나 검증 오류 배열이다. */
  function readError(data, status) {
    var d = data && data.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) {
      return d.map(function (e) {
        var where = Array.isArray(e.loc) ? e.loc.slice(1).join('.') : '';
        return (where ? where + ': ' : '') + (e.msg || '');
      }).join('\n');
    }
    return '요청 실패 (HTTP ' + status + ')';
  }

  // ---------------------------------------------------------------- 확인 모달 (화면 공용)
  function confirmAsk(title, desc, okLabel, danger, onOk) {
    $('#confirm-title').textContent = title;
    $('#confirm-desc').textContent = desc;
    $('#confirm-ok').textContent = okLabel;
    $('#confirm-ok').className = 'btn ' + (danger ? 'btn-danger' : 'btn-primary');
    confirmFn = onOk;
    $('#confirm').hidden = false;
  }

  function confirmClose() { $('#confirm').hidden = true; confirmFn = null; }

  // ---------------------------------------------------------------- 패스워드 보안 카드 (화면 공용)
  /** 평문 패스워드 점검 카드 + 일괄 암호화 — 배치(jobs)와 CDC 두 화면이 같은 위젯을 쓴다.
   *  다른 것은 넷뿐이라 인자로 받는다: 대상(target) · DOM id 접두 · 확인 문구 · 완료 후 새로고침.
   *  카드의 id 는 `<접두>sec-card` 처럼 접두만 다른 대칭 구조다(index.html 참조) —
   *  어긋나면 카드가 '확인 중…' 에서 멈추므로 새 화면을 붙일 때 이름 규칙을 지킬 것. */
  function migrationCard(opts) {
    var path = '/migration/encrypt-passwords?target=' + opts.target + '&dry_run=';
    function q(name) { return $('#' + (opts.idPrefix || '') + name); }
    function dryRun() { return api(path + 'true', { method: 'POST' }); }
    function fail(err) { toast(err.message, 'error'); }

    function render(report) {
      var card = q('sec-card');
      var plain = report.plaintext_found || 0;
      var invalid = report.invalid_password || 0;
      card.classList.remove('is-warn', 'is-ok');

      if (plain > 0) {
        card.classList.add('is-warn');
        q('stat-security').textContent = plain + '건';
        q('stat-security-foot').textContent = '평문으로 저장됨';
        q('alert-count').textContent = plain;
        q('alert-plain').hidden = false;
      } else {
        card.classList.add('is-ok');
        q('stat-security').textContent = '안전';
        q('stat-security-foot').textContent =
          invalid > 0 ? invalid + '건은 형식 오류 — 수동 확인 필요' : '모두 암호화됨';
        q('alert-plain').hidden = true;
      }
    }

    return {
      render: render,

      /** dry_run 은 읽기 전용이라 화면 진입 시 호출해도 DB 를 바꾸지 않는다. */
      check: function () {
        return dryRun().then(render).catch(onError(function () {
          // 목록 사용에는 지장 없으므로 카드에만 표시한다 ('확인 중…' 상태로 방치하지 않는다)
          q('sec-card').classList.remove('is-warn', 'is-ok');
          q('stat-security').textContent = '확인 실패';
          q('stat-security-foot').textContent = '새로고침으로 다시 시도하세요';
        }));
      },

      run: function () {
        dryRun().then(function (dry) {
          var n = dry.plaintext_found || 0;
          if (!n) { toast('암호화할 항목이 없습니다', 'ok'); return render(dry); }

          confirmAsk('패스워드 ' + n + '건을 암호화할까요?', opts.confirmDesc, '암호화하기', false, function () {
            confirmClose();
            api(path + 'false', { method: 'POST' }).then(function (res) {
              toast((res.encrypted || 0) + '건을 암호화했습니다', 'ok');
              return opts.reload();
            }).catch(onError(fail));
          });
        }).catch(onError(fail));
      }
    };
  }

  // ---------------------------------------------------------------- 인증 게이트
  function lockOut(message) {
    localStorage.removeItem(KEY_STORAGE);
    apiKey = null;
    // 모달은 z-index 가 게이트보다 높아서, 닫지 않으면 로그인 화면을 완전히 가린다
    document.querySelectorAll('.modal').forEach(function (m) { m.hidden = true; });
    confirmFn = null;
    order.forEach(function (id) { if (pages[id].reset) pages[id].reset(); });

    $('#app').hidden = true;
    $('#gate').hidden = false;
    $('#gate-key').value = '';
    document.title = TITLE;
    if (message) {
      $('#gate-error').textContent = message;
      $('#gate-error').hidden = false;
    }
  }

  function unlock(key) {
    apiKey = key;
    localStorage.setItem(KEY_STORAGE, key);
    $('#gate').hidden = true;
    $('#gate-error').hidden = true;
    $('#app').hidden = false;
    route();
  }

  // ---------------------------------------------------------------- 라우팅
  function registerPage(id, def) {
    pages[id] = def || {};
    order.push(id);
  }

  /** '#/kafka' → 'kafka'. 모르는 해시는 첫 번째로 등록된 화면으로 떨어진다. */
  function currentId() {
    var id = (location.hash || '').replace(/^#\/?/, '').split(/[/?]/)[0];
    return pages[id] ? id : order[0];
  }

  function route() {
    if (!apiKey) return;   // 게이트가 열려 있는 동안에는 화면을 그리지 않는다
    var id = currentId();

    order.forEach(function (pid) {
      var el = document.querySelector('[data-page="' + pid + '"]');
      if (el) el.hidden = pid !== id;
    });
    document.querySelectorAll('[data-nav]').forEach(function (a) {
      a.classList.toggle('is-active', a.dataset.nav === id);
    });

    var page = pages[id];
    document.title = page.title ? TITLE + ' · ' + page.title : TITLE;
    if (page.enter) page.enter();
  }

  // ---------------------------------------------------------------- 셸 이벤트
  function bindShell() {
    $('#gate-form').addEventListener('submit', function (e) {
      e.preventDefault();
      var key = $('#gate-key').value.trim();
      if (key) unlock(key);
    });
    $('#btn-disconnect').addEventListener('click', function () { lockOut(null); });
    window.addEventListener('hashchange', route);

    document.querySelectorAll('[data-confirm-close]').forEach(function (el) {
      el.addEventListener('click', confirmClose);
    });
    $('#confirm-ok').addEventListener('click', function () { if (confirmFn) confirmFn(); });
    // 화면 스크립트들이 먼저 등록돼 있다 → 그쪽은 '확인 모달이 열려 있으면 무시'로 양보한다
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !$('#confirm').hidden) confirmClose();
    });
  }

  return {
    $: $,
    html: html,
    pad: pad,
    num: num,
    toast: toast,
    emptyRow: emptyRow,
    onError: onError,
    fillSelect: fillSelect,
    rowControls: rowControls,
    bindSegFilter: bindSegFilter,
    confirmDelete: confirmDelete,
    migrationCard: migrationCard,
    api: api,
    confirm: confirmAsk,
    confirmClose: confirmClose,
    unlock: unlock,
    registerPage: registerPage,
    bindShell: bindShell,
    storageKey: KEY_STORAGE
  };
})();

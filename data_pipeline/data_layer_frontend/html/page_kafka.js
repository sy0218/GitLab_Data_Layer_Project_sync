/* =============================================================================
 * 데이터 저장소 › Kafka 토픽 조회
 * =============================================================================
 * 읽기 전용 화면. /api/kafka/topics 한 번으로 클러스터 + 토픽 전체를 받고,
 * 분류 필터·검색은 클라이언트에서 처리한다(토픽 수는 수십 개 규모).
 * ========================================================================== */

'use strict';

(function () {

  var $ = DL.$, html = DL.html, api = DL.api, toast = DL.toast, num = DL.num;

  // 서버(kafka_admin.categorize)가 붙여주는 분류 → 화면 표기
  var CATEGORY = {
    raw:      { label: '수집',   badge: 'badge-raw' },
    cdm:      { label: 'CDM',    badge: 'badge-cdm' },
    dlq:      { label: 'DLQ',    badge: 'badge-dlq' },
    lineage:  { label: '계보',   badge: 'badge-lineage' },
    internal: { label: '내부',   badge: 'badge-gray' },
    etc:      { label: '기타',   badge: 'badge-gray' }
  };

  var STATUS = {
    ok:               { label: '정상',      dot: 'dot-ok' },
    under_replicated: { label: '복제 부족',  dot: 'dot-warn' },
    offline:          { label: '오프라인',   dot: 'dot-bad' },
    error:            { label: '오류',       dot: 'dot-bad' }
  };

  var GROUP_STATE = {
    STABLE: '정상', EMPTY: '유휴', DEAD: '종료',
    PREPARING_REBALANCE: '리밸런싱', COMPLETING_REBALANCE: '리밸런싱', UNKNOWN: '알 수 없음'
  };

  // 설정 값이 어디서 왔는지 (confluent_kafka ConfigSource)
  var CONFIG_SOURCE = {
    DYNAMIC_TOPIC_CONFIG: '토픽 지정',
    DYNAMIC_BROKER_CONFIG: '브로커 지정',
    DYNAMIC_DEFAULT_BROKER_CONFIG: '브로커 기본',
    STATIC_BROKER_CONFIG: '브로커 설정파일',
    GROUP_CONFIG: '그룹 설정',
    DEFAULT_CONFIG: '기본값',
    UNKNOWN_CONFIG: '알 수 없음'
  };

  var state = { cluster: null, topics: [], filter: 'all', query: '' };

  function category(name) { return CATEGORY[name] || CATEGORY.etc; }
  function status(name) { return STATUS[name] || STATUS.error; }

  // ---------------------------------------------------------------- 로드
  function load() {
    renderSkeleton();
    // 내부 토픽까지 받아두고 '내부' 필터로 보여준다 (통계에서는 제외)
    return api('/kafka/topics?include_internal=true').then(function (data) {
      state.cluster = data.cluster;
      state.topics = data.topics || [];
      renderCluster();
      renderStats();
      renderTable();
    }).catch(DL.onError(function (err) {
      state.topics = [];
      clearStats();
      renderEmpty('토픽을 불러오지 못했습니다', err.message);
      toast(err.message, 'error');
    }));
  }

  // ---------------------------------------------------------------- 렌더링
  function renderCluster() {
    var c = state.cluster || {};
    var parts = [];
    if (c.cluster_id) parts.push('클러스터 ' + c.cluster_id);
    if (c.bootstrap) parts.push(c.bootstrap);
    $('#k-cluster').textContent = parts.join(' · ');

    var link = $('#k-ui-link');
    if (c.ui_url) {
      link.href = c.ui_url;
      link.hidden = false;
    } else {
      link.hidden = true;
    }
  }

  function pipelineTopics() {
    return state.topics.filter(function (t) { return !t.internal; });
  }

  function sumMessages(topics) {
    return topics.reduce(function (acc, t) {
      return acc + (t.message_count || 0);
    }, 0);
  }

  function clearStats() {
    ['#k-stat-topics', '#k-stat-messages', '#k-stat-brokers', '#k-stat-dlq'].forEach(function (sel) {
      $(sel).textContent = '–';
    });
    ['#k-stat-topics-foot', '#k-stat-messages-foot', '#k-stat-brokers-foot', '#k-stat-dlq-foot']
      .forEach(function (sel) { $(sel).textContent = ' '; });
    $('#k-dlq-card').classList.remove('is-warn', 'is-ok');
    $('#k-alert').hidden = true;
    $('#k-cluster').textContent = '';
    $('#k-ui-link').hidden = true;
  }

  function renderStats() {
    var pipeline = pipelineTopics();
    var internal = state.topics.length - pipeline.length;
    var partitions = pipeline.reduce(function (acc, t) { return acc + t.partition_count; }, 0);
    var dlq = state.topics.filter(function (t) { return t.category === 'dlq'; });
    var dlqCount = sumMessages(dlq);
    var brokers = (state.cluster && state.cluster.brokers) || [];
    var controller = brokers.filter(function (b) { return b.is_controller; })[0];

    $('#k-stat-topics').textContent = num(pipeline.length);
    $('#k-stat-topics-foot').textContent = internal ? '내부 토픽 ' + internal + '개 별도' : ' ';

    $('#k-stat-messages').textContent = num(sumMessages(pipeline));
    $('#k-stat-messages-foot').textContent = '파티션 ' + num(partitions) + '개 · 보존기간 내 기준';

    $('#k-stat-brokers').textContent = brokers.length ? brokers.length + '대' : '–';
    $('#k-stat-brokers-foot').textContent = controller ? '컨트롤러 #' + controller.id : ' ';

    var card = $('#k-dlq-card');
    card.classList.remove('is-warn', 'is-ok');
    $('#k-stat-dlq').textContent = num(dlqCount);
    if (dlqCount > 0) {
      card.classList.add('is-warn');
      $('#k-stat-dlq-foot').textContent = 'DLQ 토픽 ' + dlq.length + '개';
      $('#k-alert-count').textContent = num(dlqCount);
      $('#k-alert').hidden = false;
    } else {
      card.classList.add('is-ok');
      $('#k-stat-dlq-foot').textContent = dlq.length ? 'DLQ 토픽 ' + dlq.length + '개 · 비어 있음' : 'DLQ 토픽 없음';
      $('#k-alert').hidden = true;
    }
  }

  function renderSkeleton() {
    var rows = [];
    for (var i = 0; i < 4; i++) {
      rows.push('<tr>' +
        '<td><div class="skeleton" style="width:230px"></div></td>' +
        '<td><div class="skeleton" style="width:44px"></div></td>' +
        '<td><div class="skeleton" style="width:30px;margin-left:auto"></div></td>' +
        '<td><div class="skeleton" style="width:30px;margin-left:auto"></div></td>' +
        '<td><div class="skeleton" style="width:60px;margin-left:auto"></div></td>' +
        '<td><div class="skeleton" style="width:56px"></div></td>' +
        '<td></td></tr>');
    }
    $('#k-tbody').innerHTML = rows.join('');
  }

  function renderEmpty(title, desc) {
    $('#k-tbody').innerHTML = DL.emptyRow(7, '📡', title, desc, '');
  }

  function visibleTopics() {
    var q = state.query.trim().toLowerCase();
    return state.topics.filter(function (t) {
      if (state.filter === 'all' && t.internal) return false;   // '전체' 는 파이프라인 토픽만
      if (state.filter !== 'all' && t.category !== state.filter) return false;
      return !q || t.name.toLowerCase().indexOf(q) >= 0;
    });
  }

  function renderTable() {
    var topics = visibleTopics();
    if (!topics.length) {
      if (!state.topics.length) renderEmpty('토픽이 없습니다', '브로커에 등록된 토픽이 아직 없어요.');
      else if (state.query) renderEmpty('검색 결과가 없어요', '‘' + state.query + '’ 와(과) 일치하는 토픽이 없습니다.');
      else renderEmpty('조건에 맞는 토픽이 없어요', '필터를 바꿔보세요.');
      return;
    }

    $('#k-tbody').innerHTML = topics.map(function (t) {
      var cat = category(t.category);
      var st = status(t.status);
      var underReplicated = t.min_isr < t.replication_factor;

      return html`<tr data-topic="${t.name}">
        <td>
          <div class="cell-topic" title="${t.name}">${t.name}</div>
          ${t.error ? [html`<div class="cell-sub is-bad">${t.error}</div>`] : ''}
        </td>
        <td><span class="badge ${cat.badge}">${cat.label}</span></td>
        <td class="ta-r num">${t.partition_count}</td>
        <td class="ta-r num ${underReplicated ? 'is-warn' : ''}">${underReplicated ? t.min_isr + '/' + t.replication_factor : t.replication_factor}</td>
        <td class="ta-r num">${num(t.message_count)}</td>
        <td><span class="dot ${st.dot}"></span>${st.label}</td>
        <td>
          <div class="row-actions">
            <span class="icon-btn" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 6 6 6-6 6"/></svg>
            </span>
          </div>
        </td>
      </tr>`;
    }).join('');
  }

  // ---------------------------------------------------------------- 상세 모달
  function openTopic(name) {
    $('#k-modal-title').textContent = name;
    $('#k-modal-sub').textContent = '불러오는 중…';
    $('#k-modal-body').innerHTML = '<div class="modal-loading"><div class="skeleton" style="width:100%;height:64px"></div></div>';
    $('#k-modal').hidden = false;

    api('/kafka/topics/' + encodeURIComponent(name)).then(function (detail) {
      // 응답을 기다리는 사이 사용자가 닫았거나 다른 토픽을 열었으면 덮어쓰지 않는다
      if ($('#k-modal').hidden || $('#k-modal-title').textContent !== name) return;
      renderDetail(detail);
    }).catch(DL.onError(function (err) {
      if ($('#k-modal').hidden || $('#k-modal-title').textContent !== name) return;
      $('#k-modal-sub').textContent = '';
      $('#k-modal-body').innerHTML = html`<p class="note is-bad">${err.message}</p>`;
    }));
  }

  function closeTopic() { $('#k-modal').hidden = true; }

  function renderDetail(d) {
    var cat = category(d.category);
    var st = status(d.status);

    $('#k-modal-sub').innerHTML = html`<span class="badge ${cat.badge}">${cat.label}</span>
      <span class="dot ${st.dot}"></span>${st.label}`;

    $('#k-modal-body').innerHTML = [
      html`<div class="kv-grid">
        <div><p class="kv-label">파티션</p><p class="kv-value">${d.partition_count}</p></div>
        <div><p class="kv-label">복제계수</p><p class="kv-value">${d.replication_factor}</p></div>
        <div><p class="kv-label">최소 ISR</p><p class="kv-value">${d.min_isr}</p></div>
        <div><p class="kv-label">보관 메시지</p><p class="kv-value">${num(d.message_count)}</p></div>
      </div>`,
      partitionSection(d.partitions),
      groupSection(d.consumer_groups),
      configSection(d.configs)
    ].join('');
  }

  function partitionSection(partitions) {
    var rows = (partitions || []).map(function (p) {
      return html`<tr>
        <td class="num">${p.partition}</td>
        <td class="num">${p.leader === null ? '—' : p.leader}</td>
        <td class="cell-sub">${(p.replicas || []).join(', ')}</td>
        <td class="cell-sub ${p.isrs.length < p.replicas.length ? 'is-bad' : ''}">${(p.isrs || []).join(', ')}</td>
        <td class="ta-r num">${num(p.earliest)}</td>
        <td class="ta-r num">${num(p.latest)}</td>
        <td class="ta-r num">${num(p.message_count)}</td>
      </tr>`;
    });

    return html`<h3 class="section-title">파티션</h3>
      <div class="table-wrap">
        <table class="sub-table">
          <thead><tr>
            <th>#</th><th>리더</th><th>복제본</th><th>ISR</th>
            <th class="ta-r">최초 offset</th><th class="ta-r">최신 offset</th><th class="ta-r">메시지</th>
          </tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }

  function groupSection(groups) {
    if (!groups || !groups.length) {
      return '<h3 class="section-title">컨슈머 그룹</h3>' +
        '<p class="note">이 토픽에 커밋 오프셋을 가진 컨슈머 그룹이 없습니다.</p>';
    }

    var rows = groups.map(function (g) {
      var detail = g.partitions.map(function (p) {
        return 'P' + p.partition + ' ' + num(p.committed) + '/' + num(p.latest);
      }).join(' · ');
      return html`<tr>
        <td><div class="cell-name">${g.group_id}</div><div class="cell-sub">${detail}</div></td>
        <td>${GROUP_STATE[g.state] || g.state || '—'}</td>
        <td class="ta-r num ${g.total_lag ? 'is-warn' : ''}">${num(g.total_lag)}</td>
      </tr>`;
    });

    return html`<h3 class="section-title">컨슈머 그룹</h3>
      <div class="table-wrap">
        <table class="sub-table">
          <thead><tr><th>그룹 (커밋/최신 offset)</th><th>상태</th><th class="ta-r">lag</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }

  function configSection(configs) {
    if (!configs || !configs.length) {
      return '<h3 class="section-title">토픽 설정</h3><p class="note">설정을 불러오지 못했습니다.</p>';
    }

    var changed = configs.filter(function (c) { return !c.is_default; });
    var defaults = configs.filter(function (c) { return c.is_default; });

    var rows = function (list) {
      return list.map(function (c) {
        return html`<tr>
          <td class="cell-mono-key">${c.name}</td>
          <td class="cell-sub">${c.is_sensitive ? '•••' : (c.value === null ? '—' : c.value)}</td>
          <td class="cell-sub ta-r">${CONFIG_SOURCE[c.source] || c.source}</td>
        </tr>`;
      });
    };

    var head = '<thead><tr><th>설정</th><th>값</th><th class="ta-r">출처</th></tr></thead>';
    var out = '<h3 class="section-title">토픽 설정</h3>';
    if (changed.length) {
      out += '<div class="table-wrap"><table class="sub-table">' + head +
        '<tbody>' + rows(changed).join('') + '</tbody></table></div>';
    } else {
      out += '<p class="note">브로커 기본값만 사용합니다.</p>';
    }
    if (defaults.length) {
      out += html`<details class="more">
        <summary>기본값 ${defaults.length}개 보기</summary>
        <div class="table-wrap"><table class="sub-table">${[head]}<tbody>${rows(defaults)}</tbody></table></div>
      </details>`;
    }
    return out;
  }

  // ---------------------------------------------------------------- 이벤트 바인딩
  $('#k-refresh').addEventListener('click', function () { load(); });

  $('#k-filter').addEventListener('click', function (e) {
    var btn = e.target.closest('.seg-btn');
    if (!btn) return;
    selectFilter(btn.dataset.filter);
  });

  function selectFilter(value) {
    state.filter = value;
    Array.prototype.forEach.call($('#k-filter').children, function (b) {
      b.classList.toggle('is-active', b.dataset.filter === value);
    });
    renderTable();
  }

  $('#k-alert-btn').addEventListener('click', function () { selectFilter('dlq'); });

  $('#k-search').addEventListener('input', function () {
    state.query = this.value;
    renderTable();
  });

  $('#k-tbody').addEventListener('click', function (e) {
    var row = e.target.closest('[data-topic]');
    if (row) openTopic(row.dataset.topic);
  });

  document.querySelectorAll('[data-k-close]').forEach(function (el) {
    el.addEventListener('click', closeTopic);
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !$('#k-modal').hidden) closeTopic();
  });

  DL.registerPage('kafka', {
    title: 'Kafka 토픽',
    enter: load,
    reset: closeTopic
  });
})();

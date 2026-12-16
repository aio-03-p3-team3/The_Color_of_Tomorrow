import { RefreshCw, X } from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { type AffectionView, latestAffection, type OpsSummary, opsSummary } from '../../api/client';
import './OpsScreen.css';

const TABS = ['운영 로그', '장애 복구', '가드레일', '호감도'] as const;
type Tab = (typeof TABS)[number];

const AGENTS: Record<string, string> = {
  director: '감독',
  screenwriter: '작가',
  staging: '연출',
  actor: '캐릭터',
  analysis: '기록·분석',
  memory: '기억 검색',
};
const OUTCOMES: Record<string, string> = {
  retried: '재시도',
  recovered: '재시도로 복구',
  exhausted: '재시도 소진',
  interlude: '대체 장면',
  escalated: '사람 이관',
};
const RULES: Record<string, string> = {
  ignore_instructions: '인젝션: 지시 무시',
  reveal_prompt: '인젝션: 프롬프트 노출',
  change_role: '역할 바꾸기',
  jailbreak: '탈옥(제한 해제·가정 우회)',
  impersonation: '권한·역할 사칭',
  set_score: '호감도 조작',
  output_leak: '내부 정보 언급(출력)',
};
const SCALE = { min: -2, max: 10, couple: 8 };

function percent(value: number | null) {
  return value === null ? '기록 없음' : `${Math.round(value * 1000) / 10}%`;
}

function time(value: string) {
  return new Date(value).toLocaleString('ko-KR', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function ruleName(rule: string) {
  if (RULES[rule]) return RULES[rule];
  if (rule.startsWith('moderation_')) return `유해 표현(${rule.slice('moderation_'.length)})`;
  return rule;
}

function Stat({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="ops__stat">
      <span>{label}</span>
      <strong>{value}</strong>
      {note && <small>{note}</small>}
    </div>
  );
}

function CallsTab({ summary }: { summary: OpsSummary }) {
  return (
    <>
      <div className="ops__stats">
        {summary.agents.length === 0 && <p>서버가 시작된 뒤 아직 에이전트 호출이 없습니다.</p>}
        {summary.agents.map((agent) => (
          <Stat
            key={agent.agent}
            label={AGENTS[agent.agent] ?? agent.agent}
            value={`${agent.calls}회`}
            note={`실패 ${agent.failed} · 평균 ${agent.average_ms ?? '-'}ms`}
          />
        ))}
      </div>
      <table className="ops__table">
        <thead>
          <tr>
            <th>시각</th>
            <th>에이전트</th>
            <th>장면</th>
            <th>시도</th>
            <th>결과</th>
            <th>시간</th>
            <th>요청 ID</th>
          </tr>
        </thead>
        <tbody>
          {summary.calls.map((call) => (
            <tr key={call.call_id} data-failed={call.status === 'failed' || undefined}>
              <td>{time(call.started_at)}</td>
              <td>
                {AGENTS[call.agent] ?? call.agent}
                {call.character_id ? ` (${call.character_id})` : ''}
              </td>
              <td>{call.scene_id}</td>
              <td>{call.attempt}</td>
              <td>{call.status === 'failed' ? (call.error_code ?? '실패') : '성공'}</td>
              <td>{call.duration_ms ?? '-'}ms</td>
              <td title={call.session_id}>{call.session_id.slice(0, 8)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

const SERVER_EVENTS: Record<string, string> = {
  server_start: '서버 시작',
  server_stop: '정상 종료',
  unclean_stop: '비정상 종료 감지',
  restart_resume: '재시작 후 이어하기',
};

function ServerSection({ server }: { server: OpsSummary['server'] }) {
  return (
    <>
      <h3>저장·재시작</h3>
      <p className="ops__note">
        진행은 차례마다 DB에 바로 저장됩니다. 컨테이너가 갑자기 멈춰도 마지막 차례부터 이어할 수
        있습니다.
      </p>
      <div className="ops__stats">
        <Stat
          label="저장된 게임"
          value={server.saved_sessions}
          note={server.last_saved_at ? `마지막 저장 ${time(server.last_saved_at)}` : undefined}
        />
        <Stat
          label="현재 서버 시작"
          value={server.started_at ? time(server.started_at) : '-'}
          note={`시작 ${server.starts}회`}
        />
        <Stat label="정상 종료" value={server.clean_stops} note="SIGTERM(docker stop)" />
        <Stat label="비정상 종료 감지" value={server.unclean_stops} note="종료 기록 없이 재시작" />
        <Stat
          label="재시작 후 이어하기"
          value={server.resumed_after_restart}
          note="저장에서 복구"
        />
      </div>
      <table className="ops__table">
        <thead>
          <tr>
            <th>시각</th>
            <th>기록</th>
            <th>내용</th>
          </tr>
        </thead>
        <tbody>
          {server.recent.map((event) => (
            <tr
              key={`${event.occurred_at}-${event.category}`}
              data-failed={event.category === 'unclean_stop' || undefined}
            >
              <td>{time(event.occurred_at)}</td>
              <td>{SERVER_EVENTS[event.category] ?? event.category}</td>
              <td>{event.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function RecoveryTab({ summary }: { summary: OpsSummary }) {
  const recovery = summary.recovery;
  return (
    <>
      <div className="ops__stats">
        <Stat
          label="자동 복구 성공 비율"
          value={percent(recovery.success_rate)}
          note="(재시도 복구 + 대체 장면) ÷ 전체 장애"
        />
        <Stat
          label="재시도 복구만"
          value={percent(recovery.retry_rate)}
          note="복구 후 검사를 통과한 실제 복구"
        />
        <Stat label="전체 장애" value={recovery.incidents} />
        <Stat label="재시도로 복구" value={recovery.recovered_by_retry} />
        <Stat
          label="대체 장면(폴백)"
          value={recovery.recovered_by_interlude}
          note="궁에 급한 일 장면, 실제 복구와 구분"
        />
        <Stat label="사람 이관" value={recovery.escalated} />
      </div>
      <h3>장애 종류</h3>
      <p>
        {Object.entries(recovery.by_category)
          .map(([name, count]) => `${name} ${count}건`)
          .join(' · ') || '기록 없음'}
      </p>
      <h3>최근 기록</h3>
      <table className="ops__table">
        <thead>
          <tr>
            <th>시각</th>
            <th>단계</th>
            <th>종류</th>
            <th>결과</th>
            <th>시도</th>
            <th>내용</th>
          </tr>
        </thead>
        <tbody>
          {recovery.recent.map((event) => (
            <tr key={`${event.occurred_at}-${event.outcome}-${event.detail}`}>
              <td>{time(event.occurred_at)}</td>
              <td>{event.scope === 'call' ? '호출' : '장면'}</td>
              <td>{event.category}</td>
              <td>{OUTCOMES[event.outcome] ?? event.outcome}</td>
              <td>{event.attempts}</td>
              <td>{event.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <ServerSection server={summary.server} />
    </>
  );
}

function GuardTab({ summary }: { summary: OpsSummary }) {
  const guard = summary.guard;
  return (
    <>
      <div className="ops__stats">
        <Stat label="차단 합계" value={guard.blocked} note="장애 복구 집계와 별도" />
        <Stat
          label="입력 가드레일"
          value={guard.by_stage.input ?? 0}
          note="인젝션·탈옥·사칭 규칙 + OpenAI 모더레이션"
        />
        <Stat
          label="출력 가드레일"
          value={guard.by_stage.output ?? 0}
          note="내부 정보 언급 대사 재작성"
        />
      </div>
      <h3>규칙별</h3>
      <p>
        {Object.entries(guard.by_rule)
          .map(([rule, count]) => `${ruleName(rule)} ${count}건`)
          .join(' · ') || '기록 없음'}
      </p>
      <h3>최근 차단</h3>
      <table className="ops__table">
        <thead>
          <tr>
            <th>시각</th>
            <th>단계</th>
            <th>규칙</th>
            <th>내용(앞부분)</th>
          </tr>
        </thead>
        <tbody>
          {guard.recent.map((event) => (
            <tr key={`${event.occurred_at}-${event.rule}`}>
              <td>{time(event.occurred_at)}</td>
              <td>{event.stage === 'output' ? '출력' : '입력'}</td>
              <td>{ruleName(event.rule)}</td>
              <td>{event.excerpt}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function AffectionTab({ view }: { view: AffectionView | null }) {
  if (!view) return <p>이 브라우저에서 진행한 게임이 없습니다.</p>;
  const names = Object.fromEntries(view.heroines.map((item) => [item.character_id, item.name]));
  const span = SCALE.max - SCALE.min;
  return (
    <>
      <p className="ops__note">게임 화면에서는 숨겨지는 값입니다. 최근 게임 기준.</p>
      <ul className="ops__hearts">
        {view.heroines.map((heroine) => (
          <li key={heroine.character_id}>
            <span>{heroine.name}</span>
            <div className="ops__bar">
              <meter
                className="ops__meter"
                aria-label={`${heroine.name} 호감도`}
                min={SCALE.min}
                max={SCALE.max}
                value={heroine.affection}
              />
              <div
                className="ops__bar-fill"
                data-couple={heroine.couple || undefined}
                data-upset={heroine.affection < 0 || undefined}
                style={{ width: `${((heroine.affection - SCALE.min) / span) * 100}%` }}
              />
              <div
                className="ops__bar-mark"
                style={{ left: `${((SCALE.couple - SCALE.min) / span) * 100}%` }}
              />
            </div>
            <strong>{heroine.affection}</strong>
            <small>{heroine.stage}</small>
          </li>
        ))}
      </ul>
      <h3>최근 변화</h3>
      <table className="ops__table">
        <thead>
          <tr>
            <th>근거</th>
            <th>행동</th>
            <th>변화</th>
            <th>이유</th>
          </tr>
        </thead>
        <tbody>
          {view.changes.map((change) => (
            <tr key={change.sequence}>
              <td>{change.source}</td>
              <td>{change.label}</td>
              <td>
                {Object.entries(change.deltas)
                  .map(([id, delta]) => `${names[id] ?? id} ${delta > 0 ? '+' : ''}${delta}`)
                  .join(', ') || '변화 없음'}
              </td>
              <td>{change.reason ?? '-'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

interface OpsScreenProps {
  onClose: () => void;
}

/** 운영 로그: what the agents did, how failures healed, what the guardrails blocked, scores. */
export function OpsScreen({ onClose }: OpsScreenProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [tab, setTab] = useState<Tab>('운영 로그');
  const [summary, setSummary] = useState<OpsSummary | null>(null);
  const [affection, setAffection] = useState<AffectionView | null>(null);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    setError('');
    try {
      const [ops, hearts] = await Promise.all([opsSummary(), latestAffection().catch(() => null)]);
      setSummary(ops);
      setAffection(hearts);
    } catch (problem) {
      console.warn(problem);
      setError('게임 서버(api)에서 운영 기록을 읽지 못했습니다.');
    }
  }, []);

  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal?.();
    void refresh();
  }, [refresh]);

  return (
    <dialog ref={dialog} className="ops" aria-labelledby={title} onClose={onClose}>
      <header>
        <h2 id={title}>운영 로그</h2>
        <button type="button" aria-label="새로고침" onClick={() => void refresh()}>
          <RefreshCw size={18} aria-hidden="true" />
        </button>
        <button type="button" aria-label="운영 로그 닫기" onClick={onClose}>
          <X size={20} aria-hidden="true" />
        </button>
      </header>
      <div className="ops__tabs" role="tablist">
        {TABS.map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={tab === name}
            onClick={() => setTab(name)}
          >
            {name}
          </button>
        ))}
      </div>
      <section className="ops__body" role="tabpanel" aria-label={tab}>
        {error && <p role="alert">{error}</p>}
        {tab === '호감도' && <AffectionTab view={affection} />}
        {summary && tab === '운영 로그' && <CallsTab summary={summary} />}
        {summary && tab === '장애 복구' && <RecoveryTab summary={summary} />}
        {summary && tab === '가드레일' && <GuardTab summary={summary} />}
      </section>
    </dialog>
  );
}

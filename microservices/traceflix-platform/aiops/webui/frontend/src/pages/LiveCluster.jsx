import { useEffect, useRef, useState } from "react";
import {
  CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { getJSON, liveControl, liveStreamUrl } from "../api.js";

// Seconds between collected instants. Not windows/sec like the generated pages:
// a window here costs a PromQL round trip per metric, so the knob that matters is
// how often to go and ask, not how fast to replay something already in memory.
const CADENCES = [5, 10, 20, 30, 60];

export default function LiveCluster() {
  const [info, setInfo] = useState(null);
  const [snap, setSnap] = useState(null);
  const [history, setHistory] = useState([]);
  const [connected, setConnected] = useState(false);
  const [apiError, setApiError] = useState(null);
  // A configuration switch is the one control here that can legitimately be
  // refused, so unlike the generated pages this one does not swallow the error.
  const [controlError, setControlError] = useState("");
  const esRef = useRef(null);

  const refreshInfo = () =>
    getJSON("/api/live/cluster/info").then(setInfo).catch((e) => setApiError(String(e)));

  useEffect(() => {
    refreshInfo();
    const es = new EventSource(liveStreamUrl("cluster"));
    esRef.current = es;
    es.onopen = () => setConnected(true);
    es.onmessage = (e) => {
      const ev = JSON.parse(e.data);
      if (ev.type === "start") {
        setHistory(ev.history ?? []);
        if (ev.detectors) setSnap(ev);
      } else if (ev.type === "snapshot") {
        setSnap(ev);
        // A refit publishes a snapshot carrying only the status, so the page can
        // say it is refitting rather than freeze on the last scored window. There
        // are no verdicts in it and nothing to plot.
        if (!ev.detectors) return;
        const point = { window: ev.processed };
        ev.detectors.forEach((d) => { point[d.key] = d.f1; });
        setHistory((h) => [...h.slice(-400), point]);
      }
    };
    es.onerror = () => setConnected(false);
    return () => es.close();
  }, []);

  const control = (opts) => {
    setControlError("");
    return liveControl("cluster", opts)
      .then((s) => setSnap((p) => ({ ...(p ?? {}), ...s })))
      .catch((e) => setControlError(String(e.message ?? e)));
  };

  // A switch refits every model on the eligible sample, which takes seconds and
  // clears the counters, so the chart is dropped here rather than left to collect
  // points from two incomparable feature vectors.
  const switchConfig = (key) => {
    setHistory([]);
    control({ config: key }).then(refreshInfo);
  };

  const status = snap?.status ?? info?.engine;
  const dets = snap?.detectors ?? [];
  const active = snap?.active_faults ?? info?.active_faults ?? [];
  const training = snap?.training ?? info?.training;
  const chaosOk = snap?.chaos_ok ?? info?.chaos_ok;
  const isLive = info?.live;
  const config = snap?.config ?? info?.config ?? "C1";
  const configs = info?.configs ?? [];
  const current = configs.find((c) => c.key === config);
  const blocked = configs.filter((c) => !c.available);
  const fitError = snap?.config_error || info?.config_error || "";
  const store = info?.store;
  const mb = (b) => (b == null ? "—" : (b / 1e6).toFixed(1) + " MB");

  return (
    <div className="page">
      <h1>🛰 Live detection — the deployed cluster</h1>
      <p className="subtitle">
        The same six detectors as <b>Live ML</b>, on the opposite kind of data.
        There, the engine invents the fault and therefore has to invent the signals
        too, and the F1 it reports is a statement about the generator. Here neither
        half is invented: the telemetry is whatever PromQL returns for the running
        services, and the truth column is read from the <b>Chaos Mesh resources
        actually injected into the cluster</b>. Inject a fault with{" "}
        <code>make inject SVC=… FAULT=… DUR=300</code> and it appears below.
      </p>
      <p className="subtitle">
        All four observability configurations are selectable, as on Live ML, but
        they are not fitted on the same sample. A window this page collects is
        collected <i>now</i>, so all four of its pillars belong to its label; a
        window reconstructed by the historical replay carries the episode&apos;s
        metrics and present-moment values elsewhere. <b>C2–C4 are therefore fitted
        on live-recorded windows alone</b>, C1 on both, and a configuration whose
        eligible pool is too thin is refused by name rather than quietly fitted on
        whatever is to hand.
      </p>

      {/* ---- the three things that decide whether any of this means anything ---- */}
      <div style={{ margin: "4px 0 14px" }}>
        <span className={"chip " + (isLive ? "chip-green" : "chip-red")}
          title="TF_LIVE=1 — without it the collectors return generated telemetry">
          {isLive ? "TF_LIVE=1 — reading the real stack" : "TF_LIVE unset — cannot read the cluster"}
        </span>
        <span className={"chip " + (chaosOk ? "chip-green" : "chip-red")}
          title="ground truth is read from the live Chaos Mesh custom resources">
          {chaosOk ? "Chaos Mesh readable — ground truth is real"
            : "Chaos Mesh unreadable — every window would be labelled normal"}
        </span>
        {training && (
          <span className="chip chip-muted"
            title={"the models are fitted on windows collected from this cluster, "
                   + "never on the generator — " + (training.pool ?? "")}>
            fitted on {training.windows?.toLocaleString()} windows
            {training.anomalous != null && <> · {training.anomalous} anomalous</>}
            {training.prevalence != null && <> ({(training.prevalence * 100).toFixed(1)}%)</>}
            {training.pool && <> · {training.pool}</>}
          </span>
        )}
        <span className="chip chip-muted"
          title={current ? `${current.name} — ${current.represents}` : ""}>
          {info?.namespace} · {config}
          {current && <> ({current.pillars.join(" + ")})</>} · every{" "}
          {snap?.cadence_s ?? info?.cadence_s}s
        </span>
        {store && (
          <span className="chip chip-muted"
            title={store.durability + " · every instant is one transaction, and a "
                   + "fit never materialises more than " + store.fit_cap + " windows"}>
            🗄 {store.path} · {mb(store.bytes)} ·{" "}
            {store.by_origin?.live?.windows?.toLocaleString()} live +{" "}
            {store.by_origin?.replay?.windows?.toLocaleString()} replayed
          </span>
        )}
      </div>

      {!chaosOk && info && (
        <div className="callout warn">
          ⚠ <b>Ground truth cannot be read</b>{info.chaos_reason && <> — <code>{info.chaos_reason}</code></>}.
          Every window will be labelled <code>normal</code>, so precision, recall and
          F1 below are meaningless until this is fixed. The detectors themselves keep
          working; only the scoring against truth is affected.
        </div>
      )}

      <div className="controls">
        <span className={"chip " + (
          status === "live" ? "chip-green"
            : status === "error" ? "chip-red" : "chip-amber")}
          style={{ alignSelf: "center" }}>
          {status === "training" ? `⏳ refitting every detector for ${config}…`
            : status === "live" ? (snap?.paused ? "⏸ paused" : "🟢 watching the cluster")
            : status === "error" ? "⚠ engine error" : "… starting"}
        </span>
        {snap && (
          <span className="chip chip-muted" style={{ alignSelf: "center" }}>
            {snap.processed?.toLocaleString()} windows scored · up {snap.uptime_s}s
            {!connected && " · reconnecting…"}
          </span>
        )}
        <label>Observability config
          <select value={config} disabled={configs.length === 0}
            onChange={(e) => switchConfig(e.target.value)}>
            {configs.map((c) => (
              <option key={c.key} value={c.key} disabled={!c.available}
                title={`${c.pillars.join(" + ")} · ${c.windows} eligible windows `
                       + `(${c.pool}), ${c.anomalous} anomalous`}>
                {c.key} — {c.name}
                {c.available ? ` · ${c.windows} windows`
                  : ` · needs ${c.needed.windows}/${c.needed.anomalous}, has `
                    + `${c.windows}/${c.anomalous}`}
              </option>
            ))}
          </select>
        </label>
        <label>Collect every
          <select value={snap?.cadence_s ?? info?.cadence_s ?? 10}
            onChange={(e) => control({ rate: e.target.value })}>
            {CADENCES.map((c) => <option key={c} value={c}>{c}s</option>)}
          </select>
        </label>
        <button className="btn" onClick={() => control({ paused: !snap?.paused })}>
          {snap?.paused ? "▶ Resume" : "⏸ Pause"}
        </button>
        <button className="btn danger" onClick={() => { setHistory([]); control({ reset: true }); }}>
          ⟲ Reset stats
        </button>
      </div>

      {apiError && (
        <div className="callout">
          ⚠ <b>The backend has no <code>/api/live/cluster</code> endpoints</b> ({apiError}).
          Restart it so the new routes are picked up: <code>./scripts/run_webui.ps1</code>{" "}
          (or <code>python -m uvicorn webui.backend.app:app --port 8000</code> from{" "}
          <code>aiops/</code>).
        </div>
      )}
      {status === "error" && (
        <div className="callout">
          ⚠ The engine stopped: <code>{snap?.error ?? info?.error}</code>
        </div>
      )}
      {controlError && (
        <div className="callout warn">
          ⚠ <b>That configuration was refused.</b> <code>{controlError}</code>
          <br />
          The detectors are still running on <b>{config}</b> — nothing was
          restarted and no counters were cleared.
        </div>
      )}
      {fitError && (
        <div className="callout warn">
          ⚠ <b>A queued configuration switch failed to refit</b> —{" "}
          <code>{fitError}</code>. The engine kept <b>{config}</b> and the models
          fitted for it, rather than scoring live windows with a half-applied
          feature vector.
        </div>
      )}
      {blocked.length > 0 && (
        <div className="callout">
          <b>Not yet selectable:</b>{" "}
          {blocked.map((c) => `${c.key} (${c.windows} eligible, ${c.anomalous} anomalous)`)
            .join(" · ")}
          . Each needs {info?.training?.needed?.windows ?? 200} windows and{" "}
          {info?.training?.needed?.anomalous ?? 20} anomalous ones from the pool it
          is allowed to draw on — for C2–C4 that is the{" "}
          <b>{info?.training?.live?.toLocaleString() ?? "—"}</b> windows this page
          has recorded itself, not the{" "}
          <b>{info?.training?.replay?.toLocaleString() ?? "—"}</b> replayed ones.
          Leave the page running with faults injected and the gap closes on its own.
        </div>
      )}

      {/* ---- what the cluster says is broken, right now ---- */}
      <h3>Injected faults, right now</h3>
      {active.length === 0 ? (
        <p className="muted">
          Nothing is injected — every window below is genuinely normal, so the
          detectors can only be scored on false alarms. Run{" "}
          <code>make inject SVC=catalog-service FAULT=cpu_saturation DUR=300</code>{" "}
          and watch the truth column change. Allow about a minute: the OpenTelemetry
          export interval and the collector&apos;s 2-minute rate windows mean a fault
          is not visible in the metrics the instant it lands.
        </p>
      ) : (
        <div className="cards">
          {active.map((a) => (
            <div className="card" key={a.service} style={{ borderColor: "var(--red)" }}>
              <div className="kpi" style={{ color: "var(--red)" }}>{a.fault}</div>
              <div className="kpi-label"><code>{a.service}</code></div>
              <div className="muted" style={{ fontSize: 11, marginTop: 3 }}>
                read from the live Chaos Mesh resource
              </div>
            </div>
          ))}
        </div>
      )}

      {/* ---- live verdicts ---- */}
      <h3>Current window</h3>
      <div className="cards">
        {dets.map((d) => (
          <div className="card" key={d.key}
            style={{ borderColor: d.pred === 1 ? "var(--red)" : undefined }}>
            <div className="kpi" style={{ color: d.pred === 1 ? "var(--red)" : "var(--green)" }}>
              {d.pred === 1 ? "ANOMALY" : "normal"}
            </div>
            <div className="kpi-label" style={{ color: d.color }}>{d.name}</div>
            <div className="proba" title="anomaly probability">
              <div className="proba-bar" style={{ width: Math.round(d.proba * 100) + "%" }} />
              <span>p={d.proba.toFixed(2)}</span>
            </div>
            <div className="muted" style={{ fontSize: 12 }}>
              F1 <b>{d.f1.toFixed(3)}</b> · acc <b>{d.acc.toFixed(3)}</b>
            </div>
            <div className="muted" style={{ fontSize: 11, marginTop: 3 }}>
              {d.latency_ms} ms/window · {d.family}
            </div>
          </div>
        ))}
        {dets.length === 0 && (
          <div className="card">
            <div className="kpi">…</div>
            <div className="kpi-label">
              {status === "training"
                ? `fitting the detectors for ${config} on the windows eligible `
                  + `for it — tens of seconds, the LSTM most of them`
                : status === "error" ? "engine stopped — see above"
                : "attaching to the cluster engine"}
            </div>
          </div>
        )}
      </div>

      <div className="chart-box">
        <h3>Rolling F1 on real telemetry</h3>
        <ResponsiveContainer width="100%" height={320}>
          <LineChart data={history}>
            <CartesianGrid strokeDasharray="3 3" stroke="#2a2f3a" />
            <XAxis dataKey="window" stroke="#8a93a6" />
            <YAxis domain={[0, 1]} stroke="#8a93a6" />
            <Tooltip contentStyle={{ background: "#1b1f29", border: "1px solid #2a2f3a" }} />
            <Legend />
            {dets.map((d) => (
              <Line key={d.key} type="monotone" dataKey={d.key} name={d.name}
                stroke={d.color} dot={false} strokeWidth={2} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      {dets.length > 0 && (
        <>
          <h3>Running scoreboard</h3>
          <table className="table">
            <thead>
              <tr>
                <th>detector</th><th>family</th>
                <th style={{ textAlign: "right" }}>precision</th>
                <th style={{ textAlign: "right" }}>recall</th>
                <th style={{ textAlign: "right" }}>F1</th>
                <th style={{ textAlign: "right" }}>acc</th>
                <th style={{ textAlign: "right" }}>TP</th>
                <th style={{ textAlign: "right" }}>FP</th>
                <th style={{ textAlign: "right" }}>FN</th>
                <th style={{ textAlign: "right" }}>ms/win</th>
              </tr>
            </thead>
            <tbody>
              {[...dets].sort((a, b) => b.f1 - a.f1).map((d) => (
                <tr key={d.key}>
                  <td style={{ color: d.color }}><b>{d.name}</b></td>
                  <td className="muted" style={{ fontSize: 12 }}>{d.family}</td>
                  <td style={{ textAlign: "right" }}>{d.precision.toFixed(3)}</td>
                  <td style={{ textAlign: "right" }}>{d.recall.toFixed(3)}</td>
                  <td style={{ textAlign: "right" }}><b>{d.f1.toFixed(3)}</b></td>
                  <td style={{ textAlign: "right" }}>{d.acc.toFixed(3)}</td>
                  <td style={{ textAlign: "right" }}>{d.tp}</td>
                  <td style={{ textAlign: "right" }}>{d.fp}</td>
                  <td style={{ textAlign: "right" }}>{d.fn}</td>
                  <td style={{ textAlign: "right" }}>{d.latency_ms}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {snap?.feed?.length > 0 && (
        <>
          <h3>Recent windows — real services, real truth</h3>
          <div className="feed">
            <table className="table" style={{ margin: 0 }}>
              <thead>
                <tr>
                  <th>#</th><th>service</th><th>truth (Chaos Mesh)</th>
                  {dets.map((d) => <th key={d.key} style={{ color: d.color }}>{d.name}</th>)}
                </tr>
              </thead>
              <tbody>
                {snap.feed.map((f) => (
                  <tr key={f.window}>
                    <td className="muted">{f.window}</td>
                    <td><code>{f.service}</code></td>
                    <td>
                      <span className={"chip " + (f.label === 1 ? "chip-red" : "chip-green")}>
                        {f.fault}
                      </span>
                    </td>
                    {dets.map((d) => (
                      <td key={d.key}>
                        <span className={"chip " + (
                          f.preds[d.key] === f.label ? "chip-green"
                            : f.preds[d.key] === 1 ? "chip-amber" : "chip-red")}
                          title={f.preds[d.key] === f.label ? "correct"
                            : f.preds[d.key] === 1 ? "false alarm" : "missed"}>
                          {f.preds[d.key] === 1 ? "ANOM" : "norm"}
                        </span>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <div className="callout" style={{ marginTop: 18 }}>
        <b>How to read this page.</b> The configuration selector changes which
        pillars the models may see, exactly as on Live ML — but here it also
        changes which windows they may be fitted on, and the two cannot be
        separated. <b>C1</b> draws on every window on disk, live-recorded and
        historically replayed, because the metric collector takes a timestamp and
        a replayed window&apos;s metrics do belong to its label. <b>C2–C4</b> draw
        on live-recorded windows alone: a replayed window&apos;s log pillar is read
        at replay time, not at the labelled instant, so above C1 it would
        contribute signals that belong to a different moment than its label — and
        if the replay happened to run while a fault was live, that shows up as a
        better score, not a worse one. Every instant this page collects is
        committed to <code>{store?.path ?? "data/live_windows.db"}</code> as one
        transaction, with its provenance stamped by the collector rather than
        inferred later, so the eligible pool for C2–C4 grows the longer the page
        runs with faults injected. Switching refits every detector and clears the
        counters, because scores either side of a switch are not comparable. With
        a thin training set the scores are indicative, not results — and the pool
        for <b>{config}</b> is currently{" "}
        <b>{training?.windows?.toLocaleString() ?? "—"}</b> windows,{" "}
        <b>{training?.anomalous ?? "—"}</b> of them anomalous.
      </div>

      {store && (
        <div className="callout" style={{ marginTop: 12 }}>
          <b>What is bounded, and what that costs.</b> Nine windows every{" "}
          {snap?.cadence_s ?? info?.cadence_s}s is ~
          {Math.round((9 * 86400) / (snap?.cadence_s ?? info?.cadence_s ?? 10))
            .toLocaleString()}{" "}
          a day, so neither the store nor a fit may grow with the run.{" "}
          <b>Counting is done in SQL</b> — this page&apos;s header polls row counts
          and prevalence from an index and never loads a window, which is what it
          used to do on every request. <b>A fit sees at most{" "}
          {store.fit_cap?.toLocaleString()} windows</b>, newest first, every
          eligible anomalous one before any normal one; the limit is how long a
          refit may block the scoring loop, not memory.{" "}
          {training?.capped ? (
            <>It is <b>binding now</b>: the fit saw{" "}
              {training.windows?.toLocaleString()} of{" "}
              {training.store_windows?.toLocaleString()} stored windows, which
              moves the sampled anomaly rate to{" "}
              <b>{((training.prevalence ?? 0) * 100).toFixed(2)}%</b> against the
              store&apos;s true{" "}
              <b>{((training.store_prevalence ?? 0) * 100).toFixed(2)}%</b> — read
              precision with that in mind.</>
          ) : (
            <>It is not binding yet: the fit saw every one of the{" "}
              {training?.windows?.toLocaleString() ?? "—"} eligible windows, so the
              sample is the pool and its anomaly rate is the store&apos;s.</>
          )}{" "}
          <b>Retention</b> keeps the newest{" "}
          {store.keep_normal ? store.keep_normal.toLocaleString() : "∞"} normal
          windows and <b>never deletes an anomalous one at any age</b> — the
          telemetry backends have long since dropped what one was built from, so
          unlike a normal window it cannot be collected again by waiting.
          Durability: <code>{store.durability}</code>.
        </div>
      )}
    </div>
  );
}

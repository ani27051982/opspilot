// Author: Animesh Kumar Dubey
import { useState } from "react";
import { has, put, type Passage } from "./api";
import { percent } from "./format";
import { useAction, useLive } from "./live";
import { Loaded, Panel, Refusal } from "./parts";

export function Runbooks() {
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("a deployment made things worse");
  const live = useLive<{ sections: Passage[] }>(`/runbooks?${new URLSearchParams({ text: asked })}`, 60);
  return (
    <div className="content-grid">
      <Panel kicker="THE AGENTS READ THESE TOO" title="Search the runbooks">
        <form className="filters" onSubmit={(event) => { event.preventDefault(); setAsked(text.trim()); }}>
          <label>What is happening<input value={text} maxLength={500} placeholder="memory keeps growing" onChange={(event) => setText(event.target.value)} /></label>
          <button type="submit" disabled={text.trim().length < 2}>Search</button>
        </form>
        <h3>For “{asked}”</h3>
        <Loaded from={live}>
          {({ sections }) => sections.length === 0 ? <p className="quiet">No runbook fits.</p> : (
            <>{sections.map((section, i) => <details key={section.id} open={i === 0}><summary>{section.title} <span className="quiet">fits {percent(section.similarity)}</span></summary><p>{section.text}</p></details>)}</>
          )}
        </Loaded>
      </Panel>
      <Panel kicker="EVERY SAVE IS IN THE AUDIT TRAIL" title="Write a runbook">
        {has("platform-admin") ? <Write reload={live.reload} /> : <p className="quiet">A platform admin can write runbooks.</p>}
      </Panel>
    </div>
  );
}

const EMPTY = { title: "", text: "" };

function Write({ reload }: { reload: () => Promise<void> }) {
  const [id, setId] = useState("");
  const [title, setTitle] = useState("");
  const [sections, setSections] = useState([EMPTY]);
  const [saved, setSaved] = useState("");
  const { busy, error, run } = useAction();
  const change = (at: number, part: Partial<typeof EMPTY>) => setSections(sections.map((one, i) => (i === at ? { ...one, ...part } : one)));
  const ready = /^[A-Za-z0-9-]{2,40}$/.test(id) && title.trim().length >= 3 && sections.every((one) => one.title.trim().length >= 3 && one.text.trim().length >= 10);
  const save = async () => {
    await put(`/runbooks/${id}`, { title: title.trim(), sections: sections.map((one) => ({ title: one.title.trim(), text: one.text.trim() })) });
    setSaved(id);
    setId("");
    setTitle("");
    setSections([EMPTY]);
    await reload();
  };
  return (
    <form onSubmit={(event) => { event.preventDefault(); void run(save); }}>
      <Refusal text={error} />
      {saved && <div className="notice good" role="status">{saved} is saved, and the agents use it from now on.</div>}
      <label>Short name<input value={id} maxLength={40} placeholder="RB-20" onChange={(event) => setId(event.target.value.trim())} /></label>
      <label>Title<input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} /></label>
      {sections.map((section, i) => (
        <fieldset key={i}>
          <legend>Part {i + 1}</legend>
          <label>Heading<input value={section.title} maxLength={200} onChange={(event) => change(i, { title: event.target.value })} /></label>
          <label>Text<textarea rows={4} maxLength={4000} value={section.text} onChange={(event) => change(i, { text: event.target.value })} /></label>
        </fieldset>
      ))}
      <div className="actions">
        <button type="submit" disabled={busy || !ready}>Save</button>
        <button type="button" className="plain" disabled={sections.length >= 20} onClick={() => setSections([...sections, EMPTY])}>Add a part</button>
      </div>
      <p className="quiet">A short name that your company used already replaces that runbook.</p>
    </form>
  );
}

"use client";

import { BookOpen, Download, History } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import type { ResearchNoteDraft } from "@/lib/researchNotesApi";
import type { JournalButtonProps } from "../model";
import { bookmark } from "./journal";
import { JournalDialog } from "./JournalDialog";
import { useReplayNotes } from "./useReplayBook";
import styles from "./journal.module.css";

function download(notes: ResearchNoteDraft[]) {
  const contents = notes
    .map((n) =>
      [n.title, n.evidence, n.thesis, n.counter && "反证条件　" + n.counter].filter(Boolean).join("\n")
    )
    .join("\n\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\uFEFF", contents], { type: "text/plain;charset=utf-8" }));
  link.download = "PGC-研究手记.txt";
  try {
    link.click();
  } finally {
    URL.revokeObjectURL(link.href);
  }
}

export function JournalButton({ onRestore, onPause }: JournalButtonProps) {
  const { entries, owner, book } = useReplayNotes();
  const gate = useGuestAuthGate();
  const saved = entries.flatMap((note) => {
    const point = bookmark(note);
    return point ? [{ note, point }] : [];
  });
  const attempts = saved.filter(({ note }) => note.title.startsWith("回放练习 · ")).length;
  return (
    <JournalDialog
      key={owner ?? "guest"}
      title="研究手记"
      onPause={onPause}
      trigger={
        <button className={styles.book} title="研究手记" aria-label="研究手记">
          <BookOpen size={16} />
          <span>研究手记</span>
          {!!saved.length && <b>{saved.length}</b>}
        </button>
      }
    >
      {(close) => (
        <>
          {owner ? (
            <p>仅显示个人档案中的回放手记和练习，只有自己可见。</p>
          ) : (
            <p>游客手记在刷新或登录后清空，请先导出。登录后可将新记录存入个人档案。</p>
          )}
          {owner && book.isError && (
            <p role="alert">
              暂时无法更新档案。
              <button className={styles.link} onClick={() => void book.refetch()}>
                重试
              </button>
            </p>
          )}
          {owner && book.isPending && <p>正在读取研究档案…</p>}
          {(!owner || book.isSuccess) && !saved.length && (
            <h3>在回放中点「记下这一天」，之后可随时回到原来的观察池和交易日。</h3>
          )}
          {!!saved.length && (
            <div className={styles.summary}>
              <span>
                {saved.length - attempts} 条手记　{attempts} 次练习
              </span>
              <button className={styles.link} onClick={() => download(saved.map((s) => s.note))}>
                <Download size={15} />
                导出手记
              </button>
            </div>
          )}
          {saved.map(({ note, point }, i) => (
            <article key={i}>
              <button
                className={styles.link}
                onClick={() => {
                  close();
                  onRestore(point.symbols, point.day, point.selected, point.period);
                }}
              >
                <History size={16} />
                {note.title}
              </button>
              <p>{note.thesis}</p>
              {note.counter && <p>反证条件　{note.counter}</p>}
              <details>
                <summary>查看记录时的依据</summary>
                <p>{note.evidence}</p>
              </details>
            </article>
          ))}
          {!owner && (
            <button
              className={styles.subtle}
              onClick={() => {
                close();
                gate("登录后可将新手记保存到个人档案");
              }}
            >
              登录个人账户
            </button>
          )}
        </>
      )}
    </JournalDialog>
  );
}

"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BookMarked, Route } from "lucide-react";
import { StudyResults } from "@/components/screener/StudyResults";
import { describe, fail } from "@/components/screener/studyModel";
import { checkTime } from "../notebookModel";
import { library, useWrite, type Method } from "./client";
import { MethodEditor } from "./MethodEditor";
import s from "./Library.module.css";

export function Methods({
  owner,
  onLibrary,
  onUse,
}: {
  owner: string;
  onLibrary: () => void;
  onUse: (v: Method) => void;
}) {
  const [selected, setSelected] = useState<Method>();
  const [editing, setEditing] = useState(false),
    [suspend, setSuspend] = useState(false);
  const root = ["user", owner, "library", "methods"];
  const list = useQuery({ queryKey: root, gcTime: 0, queryFn: ({ signal }) => library.methods(signal) });
  const active = list.data?.find((m) => m.key === selected?.key) ?? list.data?.[0];
  const wanted = selected ?? active;
  const versions = useQuery({
    queryKey: [...root, active?.key],
    gcTime: 0,
    enabled: !!active,
    queryFn: ({ signal }) => library.methods(signal, active!.key),
  });
  const entry = useQuery({
    queryKey: [...root, wanted?.key, wanted?.revision],
    gcTime: 0,
    enabled: !!wanted,
    queryFn: ({ signal }) => library.viewMethod(wanted!, signal),
  });
  const item = entry.data;
  const src = useQuery({
    queryKey: ["user", owner, "library", "read", item?.source.key],
    gcTime: 0,
    enabled: !!item && editing,
    queryFn: ({ signal }) => library.open(item!.source, signal),
  });
  const current = active && item?.key === active.key && item.revision === active.revision;
  const refresh = () => {
    setEditing(false);
    setSuspend(false);
    setSelected(undefined);
  };
  const disable = useWrite(library.disable, refresh);
  return (
    <div className={s.space}>
      <aside className={s.index}>
        <button className={s.primary} disabled={editing} onClick={onLibrary}>
          从资料库提炼
        </button>
        {list.isError && (
          <button className="desk-button" onClick={() => void list.refetch()}>
            重新读取
          </button>
        )}
        <div className={s.scroll}>
          {list.data?.map((m) => (
            <button
              key={m.key}
              className={s.line}
              aria-pressed={active?.key === m.key}
              disabled={editing}
              onClick={() => {
                setSelected(m);
                setSuspend(false);
              }}
            >
              <b>{m.title}</b>
              <span>
                第 {m.revision} 版 · {m.active ? "已启用" : "已停用"} · {m.summary.samples} 笔完成
              </span>
            </button>
          ))}
        </div>
      </aside>
      <div className={s.page}>
        {!item ? (
          active ? (
            <p>{entry.isError ? "版本读取失败，请重新选择" : "正在读取原样本…"}</p>
          ) : (
            <div className={s.blank}>
              <div className={s.ill}>
                <BookMarked size={64} />
                <Route size={64} />
              </div>
              <h2 className="text-xl font-semibold">先从一条能核对的规则开始</h2>
              <p className="text-sm leading-7 text-ink2">
                从资料库选择文档，点击「提炼方法」。例如，把“量比大于 1.5 且成交额超过 5
                亿”转成可逐日核对的条件。启用后再按任务选用。
              </p>
            </div>
          )
        ) : editing ? (
          src.data ? (
            <MethodEditor
              owner={owner}
              previous={active}
              source={src.data}
              done={refresh}
              cancel={() => setEditing(false)}
            />
          ) : (
            <button className="desk-button" onClick={() => setEditing(false)}>
              {src.isError ? "来源不可用，返回" : "载入中，取消"}
            </button>
          )
        ) : (
          <div className={s.measure + " space-y-4"}>
            <div className={s.head}>
              <strong>
                {item.title} · 第 {item.revision} 版
              </strong>
              {current && item.active && (
                <button className={s.primary} onClick={() => onUse(item)}>
                  用于研究
                </button>
              )}
              {current && (
                <button className="desk-button" onClick={() => setEditing(true)}>
                  调整并重验
                </button>
              )}
              {current && item.active && (
                <button className="desk-button" onClick={() => setSuspend(!suspend)}>
                  停用
                </button>
              )}
            </div>
            {suspend && current && item.active && (
              <div className="rounded-xl bg-subtle p-3">
                保留已有报告和样本，后续任务将不能使用这一版。
                <button
                  className="desk-button !text-gold"
                  disabled={disable.isPending}
                  onClick={() => disable.mutate(item)}
                >
                  确认停用
                </button>
                {disable.isError && <p>{fail(disable.error)}</p>}
              </div>
            )}
            <div className={s.head}>
              {versions.data?.map((v) => (
                <button
                  className="desk-button"
                  key={v.revision}
                  aria-pressed={item.revision === v.revision}
                  onClick={() => {
                    setSelected(v);
                    setSuspend(false);
                  }}
                >
                  第 {v.revision} 版{v.active ? "" : " · 停用"}
                </button>
              ))}
            </div>
            <time className="font-mono-num text-ink2">{checkTime(item.recorded_at)}</time>
            <p className="text-ink2">归档原资料会保留已验证的方法。要停止后续任务使用，请停用此方法。</p>
            <p className="text-sm">{describe(item.study.groups)}</p>
            <StudyResults key={item.key + item.revision} result={item.result} saved />
          </div>
        )}
      </div>
    </div>
  );
}

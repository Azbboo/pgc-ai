"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Bot, RefreshCw, Settings, X } from "lucide-react";
import { api } from "@/lib/api";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";

export function SettingsModal() {
  const open = useTerminalStore((s) => s.settingsModalOpen);
  const setOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [marketReady, setMarketReady] = useState(false);
  const [stockCount, setStockCount] = useState(0);
  const [llmStatus, setLlmStatus] = useState<{
    llm_configured: boolean;
    base_url: string;
    model: string;
    engine_mode: string;
  } | null>(null);

  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com/v1");
  const [model, setModel] = useState("deepseek-chat");
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);

  const loadInfo = () => {
    api
      .systemStatus()
      .then((res) => {
        setMarketReady(res.meoz.meoz_key_configured);
        setStockCount(res.table_counts.stock_directory ?? res.table_counts.daily_quotes ?? 0);
      })
      .catch(() => {});
    api
      .agentConfig()
      .then((res) => {
        setLlmStatus(res);
        setBaseUrl(res.base_url);
        setModel(res.model);
      })
      .catch(() => {});
  };

  useEffect(() => {
    if (open) loadInfo();
  }, [open]);

  const requireLogin = () => {
    if (!accessToken) {
      setOpen(false);
      redirectToLogin("登录后可管理行情同步与个人 AI 模型配置");
      return false;
    }
    return true;
  };

  const handleSyncDirectory = async () => {
    if (!requireLogin() || !accessToken) return;
    setBusy(true);
    try {
      const res = await api.syncDirectory(accessToken);
      pushToast({
        title: "全市场股票列表已更新",
        description: `当前可检索 ${res.count} 只 A 股（支持代码/名称/拼音首字母）`,
        tone: "success",
      });
      loadInfo();
    } catch (err) {
      pushToast({ title: "同步失败", description: String(err), tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const handleSyncQuotes = async () => {
    if (!requireLogin() || !accessToken) return;
    setBusy(true);
    try {
      await api.triggerSync(accessToken);
      pushToast({ title: "近 20 个交易日行情已刷新", tone: "success" });
      loadInfo();
    } catch (err) {
      pushToast({ title: "行情刷新失败", description: String(err), tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const handleSaveLlm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!requireLogin() || !accessToken) return;
    setBusy(true);
    try {
      const res = await api.updateAgentConfig(accessToken, {
        base_url: baseUrl,
        model,
        api_key: apiKey || undefined,
      });
      setLlmStatus(res);
      setApiKey("");
      pushToast({
        title: "AI 副驾驶引擎已更新",
        description: res.engine_mode,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "保存失败", description: String(err), tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-16 z-50 w-[92vw] max-w-lg -translate-x-1/2 rounded-xl border border-hairline bg-panel p-5 shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <Settings className="h-4 w-4 text-optic" />
              行情数据源与 AI 模型设置
            </Dialog.Title>
            <Dialog.Close className="rounded p-1 text-ink2 hover:text-ink1">
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          <div className="mt-4 space-y-4 text-xs">
            {/* Market Data Sync */}
            <div className="subtle-card space-y-2.5 p-3">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-ink1">实盘行情连接状态</span>
                <span className={`font-semibold ${marketReady ? "text-down" : "text-gold"}`}>
                  {marketReady ? "已连接实盘行情源" : "离线演示模式"}
                </span>
              </div>
              <div className="text-[11px] text-ink2">
                当前股票索引池已收录 <b className="font-mono-num text-ink1">{stockCount}</b> 条标的记录。
              </div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleSyncDirectory}
                  className="flex items-center justify-center gap-1 rounded border border-optic/40 bg-optic/10 py-1.5 font-medium text-optic hover:bg-optic/20 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${busy ? "animate-spin" : ""}`} />
                  同步全市场 5000+ 股票
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleSyncQuotes}
                  className="flex items-center justify-center gap-1 rounded border border-hairline bg-panel py-1.5 font-medium text-ink1 hover:border-optic disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${busy ? "animate-spin" : ""}`} />
                  刷新近 20 日行情
                </button>
              </div>
            </div>

            {/* LLM Configuration for 3 Stock AI Agents */}
            <form onSubmit={handleSaveLlm} className="subtle-card space-y-2.5 p-3">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 font-semibold text-ink1">
                  <Bot className="h-3.5 w-3.5 text-optic" />
                  股票 AI 副驾驶大模型配置（可选）
                </span>
                <span className="text-[11px] text-gold">{llmStatus?.engine_mode || "内置量化引擎"}</span>
              </div>
              <p className="text-[11px] text-ink2">
                兼容 DeepSeek、通义千问、Gemini、GPT 或本地 Ollama；留空时自动使用内置策略引擎实时诊股。
              </p>

              <div>
                <label className="text-[11px] text-ink2">模型接口地址</label>
                <input
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="https://api.deepseek.com/v1"
                  className="font-mono-num mt-1 w-full rounded border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[11px] text-ink2">模型名称</label>
                  <input
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    placeholder="deepseek-chat"
                    className="font-mono-num mt-1 w-full rounded border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-ink2">访问密钥（仅服务端内存保存）</label>
                  <input
                    type="password"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={llmStatus?.llm_configured ? "已配置（留空保持不变）" : "sk-..."}
                    className="font-mono-num mt-1 w-full rounded border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={busy}
                className="w-full rounded bg-optic py-1.5 text-xs font-semibold text-slate-950 hover:opacity-90 disabled:opacity-50"
              >
                保存 AI 模型配置
              </button>
            </form>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

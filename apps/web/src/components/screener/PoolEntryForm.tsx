interface Props {
  savingEntry: boolean;
  onSave: (entry: { price: number; alert: boolean }) => Promise<void>;
  onCancel: () => void;
}

export function PoolEntryForm({ savingEntry, onSave, onCancel }: Props) {
  return (
    <form
      className="mt-2 space-y-2 rounded-md border border-hairline bg-subtle p-2.5 text-xs"
      onSubmit={async (event) => {
        event.preventDefault();
        if (savingEntry) return;
        const fields = new FormData(event.currentTarget);
        const price = Number(fields.get("price"));
        if (!Number.isFinite(price) || price <= 0) return;
        await onSave({ price, alert: fields.has("defense") });
      }}
    >
      <p className="leading-5 text-ink2">仅更新研究计划。实际持仓请点「确认入场 · 记成交」单独录入。</p>
      <label className="flex items-center gap-2">
        实际入场价
        <input
          name="price"
          type="number"
          step="0.01"
          min="0.01"
          max="999999"
          required
          placeholder="手动输入"
          inputMode="decimal"
          className="font-mono-num tabular-nums min-w-0 flex-1 rounded border border-hairline bg-panel px-2 py-1.5"
        />
      </label>
      <label className="flex items-center gap-2 text-ink2">
        <input type="checkbox" name="defense" />
        同时添加结构防守提醒
      </label>
      <div className="flex justify-end gap-2">
        <button type="button" disabled={savingEntry} onClick={onCancel} className="px-2 text-ink2">
          取消
        </button>
        <button type="submit" disabled={savingEntry} className="rounded bg-optic/15 px-2 py-1.5 text-optic">
          确认更新计划
        </button>
      </div>
    </form>
  );
}

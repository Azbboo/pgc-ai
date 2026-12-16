import { BetaDocument } from "@/components/auth/BetaDocument";

export const metadata = { title: "PGC 看盘 · 内测服务条款与非投顾免责声明" };

export default function TermsPage() {
  return (
    <BetaDocument
      title={metadata.title}
      related="privacy"
      sections={[
        ["工具用途", "PGC 看盘提供行情观察、选股筛选、个人交易记录和复盘工具。请使用本人账号，妥善保管登录凭据。"],
        ["非投资建议与非代客理财", "行情解读、智能问答、选股结果和成员观点仅供研究参考，不构成投资建议。平台不代客理财、不代为下单，也不承诺收益。请独立判断并自行承担交易风险。"],
        ["行情时效与内测服务", "内测期间，功能可能调整，行情可能延迟、缺失或中断。请核对报价时间和交易渠道的最新行情。发现停更时，请勿依据过期报价交易。"],
        ["交易大厅与弹幕", "请围绕市场理性交流，尊重他人隐私。禁止散布虚假消息、诱导跟单、招揽代客理财、刷屏或辱骂他人。管理员可撤回违规内容或限制发言。"],
      ]}
    />
  );
}

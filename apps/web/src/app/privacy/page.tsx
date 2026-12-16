import { BetaDocument } from "@/components/auth/BetaDocument";

export const metadata = { title: "PGC 看盘 · 数据隐私与隔离说明" };

export default function PrivacyPage() {
  return (
    <BetaDocument
      title={metadata.title}
      related="terms"
      sections={[
        ["账号安全与密码保护", "平台仅保存经过单向加密处理的密码校验值，不保存明文密码。勾选“记住用户名”后，本机将保留用户名。使用公共设备时请取消勾选，并在离开前退出登录。"],
        ["个人记录按账号隔离", "自选分组、成交记录和个人研究记录按账号严格隔离，其他普通成员无法查看。主动分享至圈内或大厅的内容会向对应范围内的成员展示。"],
        ["匿名弹幕标识", "匿名发言时，大厅用按日生成的匿名标识代替昵称。平台保留发言与账号的关联，用于处理违规。请勿在正文中透露姓名、联系方式或交易账号。"],
        ["数据导出与账号注销", "如需导出个人记录或注销账号，请通过内测邀请渠道联系管理员，说明要办理的事项。核验身份时请勿发送密码。注销前请先保存需要留存的记录。"],
      ]}
    />
  );
}

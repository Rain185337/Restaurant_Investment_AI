import type { JSX } from "react";
import { FOOTER_COMPLIANCE_TEXT } from "@/utils/compliance";
import "./layout.css";

/** 前端版本号（与 package.json 保持一致） */
export const APP_VERSION = "v0.2.0";

/**
 * 合规页脚：固定透出「示例数据 / 指数不是人数 / 月均非实时 / 不构成投资建议」与版本号。
 * 无 props 默认导出（与 App.tsx 约定一致）。
 */
export default function Footer(): JSX.Element {
  return (
    <footer>
      <div className="wrap">
        <span className="footer-compliance">{FOOTER_COMPLIANCE_TEXT}</span>
        <span className="num footer-version">{APP_VERSION} · React + FastAPI</span>
      </div>
    </footer>
  );
}

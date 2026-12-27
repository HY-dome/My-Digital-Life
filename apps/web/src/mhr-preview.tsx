import React from "react";
import ReactDOM from "react-dom/client";
import MhrNativeViewport from "./MhrNativeViewport";
import "./styles.css";

function MhrPreview() {
  return (
    <main className="mhr-preview-shell">
      <header className="mhr-preview-header">
        <div>
          <div className="eyebrow"><span /> MY DIGITAL LIFE / MODEL LAB</div>
          <h1>MHR <em>人体模型实验室</em></h1>
          <p>直接连接本机 MHR 推理服务，检查真实模型网格、127 关节骨架、姿态参数与面部表情。此预览不依赖账户登录、主 API 或数据库。</p>
        </div>
        <a className="mhr-preview-back" href="/">返回数字生命控制中心</a>
      </header>

      <section className="panel mhr-preview-panel">
        <div className="panel-head">
          <span>01 / MHR 原生三维人体视口</span>
          <span className="live-tag">LOCAL RUNTIME</span>
        </div>
        <MhrNativeViewport storageNamespace="mhr-local-preview" />
      </section>

      <footer className="mhr-preview-footer">
        <span>仅验证 MHR 模型渲染与参数响应</span>
        <span>不代表动作生物力学、医学解剖或自主行为已通过验收</span>
      </footer>
    </main>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><MhrPreview /></React.StrictMode>
);

// 按需添加允许嵌入设计器的项目来源（协议、域名及端口，不含路径）。
// 例如：'https://project.example.com'。不要在浏览器配置里填写密钥。
const trustedProjectOrigins = [];
let needsHostBridge = false;
if (window.parent !== window) {
  try {
    needsHostBridge = window.parent.location.origin !== window.location.origin;
  } catch {
    needsHostBridge = true;
  }
}
window.__LOWCODE_CONFIG__ = { apiBase: '/api/v1' };
// 直接打开可查看页面；跨域嵌入时必须使用可信项目提供的身份桥。
if (needsHostBridge) {
  window.__LOWCODE_CONFIG__.crossOriginHost = { trustedOrigins: trustedProjectOrigins };
}

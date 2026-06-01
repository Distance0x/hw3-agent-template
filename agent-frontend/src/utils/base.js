/**
 * 运行时检测 APP 挂载路径前缀
 *
 * CRA 构建时（homepage: "."）会将主 JS bundle 放在
 * /PREFIX/static/js/main.xxx.js
 * 通过找到这个 script 标签，反推出 PREFIX。
 *
 * 例如：挂载在 /hw1stu40/ 时，APP_BASE = '/hw1stu40'
 *       挂载在 /      时，APP_BASE = ''
 */
const getAppBase = () => {
  const scripts = Array.from(document.querySelectorAll('script[src]'));
  const appScript = scripts.find(s => /\/static\/js\//.test(s.src));
  if (appScript) {
    const pathname = new URL(appScript.src).pathname;
    return pathname.replace(/\/static\/js\/.*$/, '');
  }
  return '';
};

export const APP_BASE = getAppBase();

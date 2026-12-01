// 子路径（base path）工具。整站挂在 /ontic 下，SvelteKit 不会自动给
// 根相对 URL（/xxx）加上 base，需要在 <a href> / goto() 里手动加；
// 而 $page.url.pathname 是带 base 的完整路径（如 /ontic/admin），比较时再剥掉。

import { base } from '$app/paths';

export { base };

/** 应用内根相对路径 -> 带 base 前缀的完整路径，用于 <a href> 与 goto()。 */
export function to(path: string): string {
  if (path === '/') return `${base}/`;
  return `${base}${path}`;
}

/** 完整路径 -> 应用内路径（剥掉 base），用于与 $page.url.pathname 比较。 */
export function from(pathname: string): string {
  if (!pathname.startsWith(base)) return pathname;
  const rest = pathname.slice(base.length);
  return rest === '' ? '/' : rest;
}

/** Display declarations, never infer host compatibility from a browser or description. */
export const platformNames = {windows:'Windows',linux:'Linux',macos:'macOS'} as const;
type Platform = keyof typeof platformNames;
export type PlatformInfo = {
  supported: Platform[]; conditional: Platform[]; note: string; source?: string;
};
export function pluginPlatforms(one:{repository:string;version?:string;keywords?:readonly string[]}):PlatformInfo {
  const platforms = Object.keys(platformNames) as Platform[];
  const tags = new Set(one.keywords);
  const conditional = platforms.filter(id => tags.has(`platform-${id}-conditional`));
  const supported = platforms.filter(id => tags.has(`platform-${id}`) && !conditional.includes(id));
  if (supported.length || conditional.length) {
    const source = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/?$/.test(one.repository) ? one.repository : undefined;
    return {supported, conditional, source,
      note:conditional.length ? '有条件支持的平台需满足作者列出的运行环境。请查看项目说明。' : '运行平台由插件作者声明。'};
  }
  // The two reviewed releases share the same runtime requirements.
  if(['https://github.com/ar15mod3/infinity-comfyui', 'https://github.com/ar15mod3/infinity-comfyui-preview'].includes(one.repository.toLowerCase()) && ['0.2.4','0.2.5'].includes((one.version||'').replace(/^v/,'')))return {
    supported:['windows'],conditional:['linux'],
    note:'Windows 支持本机部署。Linux 仅连接 Windows 上的 ComfyUI；生图服务必须使用 Windows 秋叶整合包。macOS 未声明。',
    source:one.repository+'#运行环境',
  };
  return {supported:[],conditional:[],note:'作者尚未声明该版本的运行平台。安装前请查看项目说明，确认系统和依赖要求。'};
}
export function platformSummary(info:PlatformInfo):string {
  const values=[...info.supported.map(id=>platformNames[id]),...info.conditional.map(id=>platformNames[id]+'（有条件）')];
  return values.length?values.join(' / '):'平台未声明';
}

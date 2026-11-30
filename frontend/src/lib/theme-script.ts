/** Inline <head> script (server-safe module): applies the saved light/dark mode and colour theme before first paint,
 * and clears the one-time "reloaded after a new release" flag once a page has loaded fine. Keys match lib/theme.tsx. */
export const appearanceScript = `try{var d=document.documentElement,m=localStorage.getItem('netpilot.theme')||'system',p=localStorage.getItem('netpilot.palette')||'netpilot';if(m==='dark'||(m==='system'&&matchMedia('(prefers-color-scheme: dark)').matches))d.classList.add('dark');d.setAttribute('data-theme',p)}catch(e){}` +
  `;setTimeout(function(){try{sessionStorage.removeItem('netpilot.reloaded')}catch(e){}},10000)`;

// Reusable design tokens module for premium dark-mode styling
export const DesignTokens = {
  colors: {
    background: 'hsl(222, 47%, 6%)',
    backgroundCard: 'hsl(223, 47%, 11%)',
    backgroundCardHover: 'hsl(223, 47%, 15%)',
    primary: 'hsl(210, 100%, 50%)',
    primaryGlow: 'hsla(210, 100%, 50%, 0.15)',
    accent: 'hsl(280, 100%, 65%)',
    success: 'hsl(145, 80%, 45%)',
    warning: 'hsl(40, 95%, 55%)',
    danger: 'hsl(0, 85%, 55%)',
    text: 'hsl(210, 17%, 95%)',
    textMuted: 'hsl(215, 15%, 65%)',
    border: 'hsl(217, 30%, 18%)',
  },
  typography: {
    fontFamily: '"Outfit", "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
    titleSize: '2.25rem',
    subtitleSize: '1.25rem',
    bodySize: '0.95rem',
  },
  animations: {
    transitionFast: '0.2s cubic-bezier(0.4, 0, 0.2, 1)',
    transitionNormal: '0.35s cubic-bezier(0.4, 0, 0.2, 1)',
    pulseGlow: 'pulse-glow 2s infinite ease-in-out',
  }
};

export const applyTokens = (element) => {
  if (!element || !element.style) return;
  Object.entries(DesignTokens.colors).forEach(([key, val]) => {
    element.style.setProperty(`--color-${key}`, val);
  });
};

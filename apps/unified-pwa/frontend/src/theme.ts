import { createTheme } from "@mui/material/styles";

// One design system (Material UI) for every screen; each screen borrows
// the layout pattern of its reference app (Today / library / inbox /
// status page), not its components. See Issue #289 and the UI/UX policy
// in my-environment docs/agent-ops/ui-ux-reference-policy.md.
export const theme = createTheme({
  cssVariables: { colorSchemeSelector: "class" },
  colorSchemes: {
    light: {
      palette: {
        primary: { main: "#0b57d0" },
        background: { default: "#fdfbff", paper: "#ffffff" },
      },
    },
    dark: {
      palette: {
        primary: { main: "#a8c7fa" },
        background: { default: "#131314", paper: "#1e1f20" },
      },
    },
  },
  shape: { borderRadius: 16 },
  typography: {
    fontFamily:
      'system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif',
  },
  components: {
    MuiButton: {
      styleOverrides: {
        root: { minHeight: 44, borderRadius: 999, textTransform: "none" },
      },
    },
    MuiTab: {
      styleOverrides: {
        root: { minHeight: 48, textTransform: "none", fontWeight: 600 },
      },
    },
    MuiCheckbox: {
      styleOverrides: {
        root: { padding: 10 },
      },
    },
  },
});

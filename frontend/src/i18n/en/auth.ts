/** English: auth. Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  welcome: "Welcome to DoubleA",
  tagline: "Plan sharper. Ship faster. Build together.",
  signIn: "Sign In",
  signUp: "Sign Up",
  signingIn: "Signing in…",
  email: "Email",
  password: "Password",
  emailPlaceholder: "you@company.com",
  or: "or",
  microsoft: "Sign in with Microsoft",
  microsoftSoon: "Microsoft sign-in isn't set up yet.",
  microsoftBusy: "Opening Microsoft…",
  signUpClosed: "Sign-up isn't open yet. Ask a workspace admin to invite you.",
  chooseRole: "Choose a role",
  chooseRoleHint: "You can switch later from your avatar menu.",
  roles: "Sign-in roles",
  platformConsole: "Platform console: workspaces and users",
  anotherAccount: "Use another account",
  /** The page Microsoft sign-in returns to. */
  callback: {
    title: "Signing in",
    working: "Finishing sign-in with Microsoft…",
  },
  /** Why Microsoft sign-in ended without a session (shown on the sign-in card). */
  entra: {
    cancel: "Microsoft sign-in was cancelled.",
    failed: "Microsoft sign-in didn't work. Try again.",
    denied: "This Microsoft account has no access to DoubleA. Ask a workspace admin to invite you.",
    expired: "Microsoft sign-in expired or was started in another browser. Try again.",
  },
  errors: {
    emailRequired: "Enter your email.",
    emailInvalid: "Enter a valid email address.",
    passwordRequired: "Enter your password.",
    badCredentials: "Email or password doesn't match.",
    noRole: "Your account has no access yet. Ask a workspace admin to invite you.",
    selectionExpired: "This sign-in has expired. Sign in again.",
    rateLimited: "Too many attempts. Wait a minute, then try again.",
    network: "Can't reach DoubleA. Check your connection and try again.",
    server: "Something went wrong on our side. Try again in a moment.",
  },
};

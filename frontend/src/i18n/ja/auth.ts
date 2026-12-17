import type { RawDict } from "../en";

/** 日本語: auth. Same keys as en/auth.ts (checked by `satisfies`). */
export default {
  welcome: "DoubleA へようこそ",
  tagline: "計画はシャープに。リリースはスピーディーに。チームはひとつに。",
  signIn: "サインイン",
  signUp: "新規登録",
  signingIn: "サインインしています…",
  email: "メールアドレス",
  password: "パスワード",
  emailPlaceholder: "you@company.com",
  or: "または",
  microsoft: "Microsoft でサインイン",
  microsoftSoon: "Microsoft でのサインインはまだ設定されていません。",
  microsoftBusy: "Microsoft を開いています…",
  signUpClosed: "新規登録はまだ受け付けていません。ワークスペース管理者に招待を依頼してください。",
  chooseRole: "ロールを選択",
  chooseRoleHint: "あとからアバターのメニューで切り替えられます。",
  roles: "サインインできるロール",
  platformConsole: "プラットフォームコンソール：ワークスペースとユーザーの管理",
  anotherAccount: "別のアカウントを使う",
  callback: {
    title: "サインイン中",
    working: "Microsoft でのサインインを完了しています…",
  },
  entra: {
    cancel: "Microsoft でのサインインはキャンセルされました。",
    failed: "Microsoft でサインインできませんでした。もう一度お試しください。",
    denied:
      "この Microsoft アカウントには DoubleA へのアクセス権がありません。ワークスペース管理者に招待を依頼してください。",
    expired:
      "Microsoft でのサインインの有効期限が切れたか、別のブラウザーで開始されました。もう一度お試しください。",
  },
  errors: {
    emailRequired: "メールアドレスを入力してください。",
    emailInvalid: "有効なメールアドレスを入力してください。",
    passwordRequired: "パスワードを入力してください。",
    badCredentials: "メールアドレスまたはパスワードが正しくありません。",
    noRole: "このアカウントにはまだアクセス権がありません。ワークスペース管理者に招待を依頼してください。",
    selectionExpired: "サインインの有効期限が切れました。もう一度サインインしてください。",
    rateLimited: "試行回数が多すぎます。少し待ってから、もう一度お試しください。",
    network: "DoubleA に接続できません。接続を確認して、もう一度お試しください。",
    server: "サーバーで問題が発生しました。しばらくしてから、もう一度お試しください。",
  },
} satisfies RawDict["auth"];

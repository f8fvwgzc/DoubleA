import { AuthFrame } from "~/components/custom/session/AuthFrame";
import { LoginCard } from "~/components/custom/session/LoginCard";

/** Shown whenever there is no session: brand top-left, theme + language top-right, the card centered. */
export default function LoginPage() {
  return (
    <AuthFrame>
      <LoginCard />
    </AuthFrame>
  );
}

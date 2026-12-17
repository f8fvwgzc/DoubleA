import Link from 'next/link';
import Script from 'next/script';

export default function RootRedirect() {
  return (
    <>
      <Script id="lang-redirect" strategy="beforeInteractive">
        {`location.replace(navigator.language && navigator.language.toLowerCase().startsWith('ja') ? '/ja' : '/en')`}
      </Script>
      <p style={{ padding: 24 }}>
        <Link href="/en">English</Link> · <Link href="/ja">日本語</Link>
      </p>
    </>
  );
}

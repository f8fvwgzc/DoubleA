import type { ReactNode } from 'react';

// `/` only picks a language and moves on (a static export has no middleware to do it).
export default function RootRedirectLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: 'system-ui, sans-serif' }}>{children}</body>
    </html>
  );
}

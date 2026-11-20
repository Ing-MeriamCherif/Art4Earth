/** Re-mounted on every navigation: each page rises in with a short un-blur (see .page-enter). */
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="page-enter">{children}</div>;
}

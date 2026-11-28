import { TextLink } from "./primitives";
import { docsUrl } from "./site-config";

/**
 * Link to a documentation page. Renders nothing when no docs site is configured
 * (NEXT_PUBLIC_DOCS_URL), so the marketing pages never show a dead link.
 */
export function DocsLink({
  path = "",
  className,
  children,
}: {
  path?: string;
  className?: string;
  children: React.ReactNode;
}) {
  const href = docsUrl(path);
  if (!href) return null;
  return (
    <TextLink href={href} external className={className}>
      {children}
    </TextLink>
  );
}

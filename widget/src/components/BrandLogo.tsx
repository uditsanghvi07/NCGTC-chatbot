import logoUrl from "../assets/ncgtc-logo.png";

type Props = {
  size?: number;
  className?: string;
  alt?: string;
  /** Decorative only — hides from screen readers when true */
  decorative?: boolean;
};

/** Official NCGTC mark — use instead of the letter "N". */
export function BrandLogo({
  size = 36,
  className = "",
  alt = "NCGTC",
  decorative = true,
}: Props) {
  return (
    <img
      src={logoUrl}
      width={size}
      height={size}
      alt={decorative ? "" : alt}
      aria-hidden={decorative || undefined}
      draggable={false}
      className={[
        "shrink-0 object-contain select-none",
        "drop-shadow-[0_2px_8px_rgba(0,52,95,0.18)]",
        className,
      ].join(" ")}
      style={{ width: size, height: size }}
    />
  );
}

export { logoUrl };

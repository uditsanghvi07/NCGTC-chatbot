import { FormEvent, useState } from "react";

export function haystackMatch(parts: Array<string | number | null | undefined>, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return parts
    .map((p) => String(p ?? "").toLowerCase())
    .join(" ")
    .includes(needle);
}

export function SearchBar({
  placeholder,
  onSearch,
}: {
  placeholder: string;
  onSearch: (query: string) => void;
}) {
  const [value, setValue] = useState("");

  function apply(next: string) {
    setValue(next);
    onSearch(next);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    onSearch(value);
  }

  return (
    <form onSubmit={submit} className="admin-search">
      <input
        type="search"
        value={value}
        onChange={(e) => apply(e.target.value)}
        placeholder={placeholder}
        className="admin-search__input"
        aria-label="Search"
      />
      <button type="submit" className="admin-action">
        Search
      </button>
    </form>
  );
}

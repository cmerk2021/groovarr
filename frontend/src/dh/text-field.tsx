import type { InputHTMLAttributes } from "react";
import "./text-field.css";

export function TextField({ label, ...props }: { label: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="dh-field">
      <span>{label}</span>
      <input {...props} />
    </label>
  );
}

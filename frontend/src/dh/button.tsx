import type { ButtonHTMLAttributes } from "react";
import "./button.css";

export function Button({ children, ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button className="dh-button" type="button" {...props}>
      {children}
    </button>
  );
}

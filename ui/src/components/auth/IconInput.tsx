"use client";

import { Eye, EyeOff, type LucideIcon } from "lucide-react";
import { type ComponentProps, useState } from "react";

import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

type Props = ComponentProps<typeof Input> & { icon: LucideIcon };

/** Text input with a leading icon; a `password` type gets a show/hide toggle. */
export function IconInput({ icon: Icon, type, className, ...props }: Props) {
  const [visible, setVisible] = useState(false);
  const isPassword = type === "password";
  return (
    <div className="relative">
      <Icon className="pointer-events-none absolute left-3.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
      <Input
        {...props}
        type={isPassword && visible ? "text" : type}
        className={cn("h-11 bg-background/40 pl-10", isPassword && "pr-11", className)}
      />
      {isPassword && (
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Hide password" : "Show password"}
          className="absolute right-1.5 top-1/2 flex size-8 -translate-y-1/2 cursor-pointer items-center justify-center rounded-md text-muted-foreground hover:text-foreground"
        >
          {visible ? <Eye className="size-4" /> : <EyeOff className="size-4" />}
        </button>
      )}
    </div>
  );
}

"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

interface RadioGroupProps {
  value?: string;
  onValueChange?: (value: string) => void;
  className?: string;
  children: React.ReactNode;
}

function injectRadioProps(
  child: React.ReactNode,
  groupValue: string | undefined,
  onValueChange: ((value: string) => void) | undefined,
): React.ReactNode {
  if (!React.isValidElement(child)) return child;

  const childValue = (child.props as { value?: string }).value;

  // Direct RadioGroupItem — inject checked + onChange
  if (typeof child.type !== "string" && (child.type as { displayName?: string }).displayName === "RadioGroupItem") {
    return React.cloneElement(child, {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      ...(child.props as any),
      checked: childValue === groupValue,
      onChange: () => onValueChange?.(childValue ?? ""),
    });
  }

  // Wrapper element — recurse into its children
  const grandChildren = (child.props as { children?: React.ReactNode }).children;
  if (grandChildren) {
    return React.cloneElement(child, {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      ...(child.props as any),
      children: React.Children.map(grandChildren, (gc) =>
        injectRadioProps(gc, groupValue, onValueChange),
      ),
    });
  }

  return child;
}

const RadioGroup = React.forwardRef<HTMLDivElement, RadioGroupProps>(
  ({ className, children, value, onValueChange, ...props }, ref) => {
    return (
      <div
        ref={ref}
        className={cn("grid gap-2", className)}
        role="radiogroup"
        {...props}
        data-value={value}
      >
        {React.Children.map(children, (child) =>
          injectRadioProps(child, value, onValueChange)
        )}
      </div>
    );
  }
);
RadioGroup.displayName = "RadioGroup";

interface RadioGroupItemProps
  extends Omit<React.InputHTMLAttributes<HTMLInputElement>, "type"> {
  value?: string;
  checked?: boolean;
  onChange?: () => void;
  id?: string;
}

const RadioGroupItem = React.forwardRef<HTMLInputElement, RadioGroupItemProps>(
  ({ className, id, value, checked, onChange, ...props }, ref) => {
    const inputId = id ?? value;
    return (
      <input
        ref={ref}
        type="radio"
        id={inputId}
        className={cn(
          "h-4 w-4 accent-primary ring-offset-background focus:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50",
          className
        )}
        checked={checked}
        onChange={onChange}
        value={value}
        {...props}
      />
    );
  }
);
RadioGroupItem.displayName = "RadioGroupItem";

export { RadioGroup, RadioGroupItem };

import { splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

type Div = JSX.HTMLAttributes<HTMLDivElement>;
const make = (base: string) => (props: Div) => {
  const [l, rest] = splitProps(props, ["class"]);
  return <div class={cn(base, l.class)} {...rest} />;
};

export const Card = make("flex flex-col gap-6 rounded-xl border bg-card py-6 text-card-foreground shadow-sm");
export const CardHeader = make("grid auto-rows-min items-start gap-1.5 px-6");
export const CardTitle = make("leading-none font-semibold");
export const CardDescription = make("text-sm text-muted-foreground");
export const CardContent = make("px-6");
export const CardFooter = make("flex items-center px-6");

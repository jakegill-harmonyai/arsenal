import * as React from "react"
import { Combobox as ComboboxPrimitive } from "@base-ui/react/combobox"

import { cn } from "@/lib/utils"
import { CheckIcon, ChevronDownIcon, PlusIcon, SearchIcon } from "lucide-react"

/** One row in the list. `description` is the second line, and searching matches it as well as the label. */
export interface ComboboxOption {
  value: string
  label: string
  description?: string
}

export function comboboxMatches(option: ComboboxOption, query: string) {
  const needle = query.trim().toLowerCase()

  if (needle === "") {
    return true
  }

  return `${option.label} ${option.description ?? ""}`.toLowerCase().includes(needle)
}

/**
 * Options are plain objects, so they are compared by their `value` rather than by reference —
 * without this a caller that rebuilds its list each render would look like a constant selection change.
 */
function sameOption(a: ComboboxOption, b: ComboboxOption) {
  return a?.value === b?.value
}

/** With `multiple`, the value is an array and the popup stays open after each pick. */
function Combobox<Multiple extends boolean | undefined = false>({
  ...props
}: ComboboxPrimitive.Root.Props<ComboboxOption, Multiple>) {
  return (
    <ComboboxPrimitive.Root<ComboboxOption, Multiple>
      filter={comboboxMatches}
      isItemEqualToValue={sameOption}
      itemToStringLabel={(option) => option?.label ?? ""}
      itemToStringValue={(option) => option?.value ?? ""}
      {...props}
    />
  )
}

function ComboboxTrigger({
  className,
  size = "default",
  children,
  ...props
}: ComboboxPrimitive.Trigger.Props & {
  size?: "xs" | "sm" | "default" | "lg" | "xl"
}) {
  return (
    <ComboboxPrimitive.Trigger
      data-slot="combobox-trigger"
      data-size={size}
      className={cn(
        "flex w-fit min-w-0 max-w-full items-center justify-between gap-1.5 rounded-lg border border-input bg-transparent py-2 pr-2 pl-2.5 text-sm whitespace-nowrap transition-colors outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 data-[size=default]:h-8 data-[size=lg]:h-9 data-[size=sm]:h-7 data-[size=xl]:h-11 data-[size=xl]:pr-3.5 data-[size=xl]:pl-5 data-[size=xl]:text-base data-[size=xs]:h-6 data-[size=xs]:text-xs dark:bg-input/30 dark:hover:bg-input/50 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className
      )}
      {...props}
      /* Forced after the spread: a trigger inside a form must never submit it. */
      type="button"
    >
      {children}
      <ComboboxPrimitive.Icon
        render={<ChevronDownIcon className="pointer-events-none size-4 text-muted-foreground" />}
      />
    </ComboboxPrimitive.Trigger>
  )
}

function ComboboxValue({
  className,
  ...props
}: ComboboxPrimitive.Value.Props & { className?: string }) {
  return (
    <span data-slot="combobox-value" className={cn("block min-w-0 flex-1 truncate text-left", className)}>
      <ComboboxPrimitive.Value {...props} />
    </span>
  )
}

/**
 * The popup, with the search box above the list. Unlike a select, the input owns focus here —
 * that is the whole reason this is a combobox and not a `Select` with a box bolted on.
 */
function ComboboxContent({
  className,
  children,
  side = "bottom",
  sideOffset = 4,
  align = "start",
  searchPlaceholder = "Search",
  searchClassName,
  ...props
}: ComboboxPrimitive.Popup.Props &
  Pick<ComboboxPrimitive.Positioner.Props, "align" | "side" | "sideOffset"> & {
    searchPlaceholder?: string
    /** Overrides the search box, e.g. a smaller one in a dense side panel. */
    searchClassName?: string
  }) {
  return (
    <ComboboxPrimitive.Portal>
      <ComboboxPrimitive.Positioner
        side={side}
        sideOffset={sideOffset}
        align={align}
        className="isolate z-50"
      >
        <ComboboxPrimitive.Popup
          data-slot="combobox-content"
          className={cn(
            "relative isolate z-50 flex max-h-(--available-height) w-(--anchor-width) min-w-36 origin-(--transform-origin) flex-col overflow-hidden rounded-lg bg-popover text-popover-foreground shadow-md ring-1 ring-foreground/10 duration-100 data-[side=bottom]:slide-in-from-top-2 data-[side=top]:slide-in-from-bottom-2 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95",
            className
          )}
          {...props}
        >
          <div className="shrink-0 border-b p-1.5">
            <div className="relative">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <ComboboxPrimitive.Input
                aria-label={searchPlaceholder}
                placeholder={searchPlaceholder}
                className={cn(
                  "h-9 w-full rounded-md border border-input bg-transparent pr-2 pl-8 text-base outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50",
                  searchClassName
                )}
              />
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-1">{children}</div>
        </ComboboxPrimitive.Popup>
      </ComboboxPrimitive.Positioner>
    </ComboboxPrimitive.Portal>
  )
}

function ComboboxList({ className, ...props }: ComboboxPrimitive.List.Props) {
  return <ComboboxPrimitive.List data-slot="combobox-list" className={cn("outline-none", className)} {...props} />
}

const ComboboxGroup = ComboboxPrimitive.Group
const ComboboxGroupLabel = ComboboxPrimitive.GroupLabel
const ComboboxCollection = ComboboxPrimitive.Collection

function ComboboxItem({
  className,
  children,
  description,
  badge,
  ...props
}: ComboboxPrimitive.Item.Props & { description?: React.ReactNode; badge?: React.ReactNode }) {
  return (
    <ComboboxPrimitive.Item
      data-slot="combobox-item"
      className={cn(
        "relative flex w-full min-w-0 cursor-default items-center gap-1.5 rounded-md py-2 pr-8 pl-2 text-base outline-hidden select-none data-highlighted:bg-accent data-highlighted:text-accent-foreground data-selected:bg-primary/20 data-disabled:pointer-events-none data-disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className
      )}
      {...props}
    >
      <span className="flex min-w-0 max-w-full flex-1 flex-col gap-0.5">
        <span className="flex items-center justify-between gap-2">
          <span className="min-w-0 truncate">{children}</span>
          {badge && (
            <span className="flex flex-wrap items-center justify-end gap-1 text-xs font-normal normal-case">{badge}</span>
          )}
        </span>
        {description && (
          <span className="truncate text-sm font-normal normal-case text-muted-foreground">{description}</span>
        )}
      </span>
      <ComboboxPrimitive.ItemIndicator
        render={<span className="pointer-events-none absolute right-2 flex size-4 items-center justify-center" />}
      >
        <CheckIcon className="pointer-events-none text-primary!" />
      </ComboboxPrimitive.ItemIndicator>
    </ComboboxPrimitive.Item>
  )
}

/** A row that performs an action rather than selecting a value, kept out of the filtered list. */
function ComboboxAddItem({
  className,
  children,
  ...props
}: React.ComponentProps<"button">) {
  return (
    <div className="shrink-0 border-t p-1">
      <button
        type="button"
        data-slot="combobox-add-item"
        className={cn(
          "flex w-full cursor-default items-center gap-2 rounded-md px-2 py-2 text-base font-medium text-primary outline-hidden select-none hover:bg-accent focus-visible:bg-accent",
          className
        )}
        {...props}
      >
        <PlusIcon className="size-4" />
        {children}
      </button>
    </div>
  )
}

function ComboboxEmpty({ className, ...props }: ComboboxPrimitive.Empty.Props) {
  return (
    <ComboboxPrimitive.Empty
      data-slot="combobox-empty"
      className={cn("px-2 py-6 text-center text-sm text-muted-foreground empty:p-0", className)}
      {...props}
    />
  )
}

export {
  Combobox,
  ComboboxTrigger,
  ComboboxValue,
  ComboboxContent,
  ComboboxList,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxCollection,
  ComboboxItem,
  ComboboxAddItem,
  ComboboxEmpty,
}

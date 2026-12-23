import { useRef, useState, type PointerEvent, type ReactNode, type Ref } from "react";
import { ScrollArea } from "@base-ui/react/scroll-area";

// The report table's scroll surface and column sizing are independent of its query and editing model.
const MIN_COLUMN_WIDTH = 48;
export function useReportColumns(
    columns: { key: string; grow?: number }[],
    widths: Record<string, number>,
    onWidthChange: (key: string, width: number) => void,
) {
    // A drag only holds its width until it ends; the widths are then saved.
    const [draftWidths, setDraftWidths] = useState<Record<string, number>>({});
    const columnWidths: Record<string, number> = { ...widths, ...draftWidths };
    const columnDrag = useRef<{
        columnName: string;
        pointerX: number;
        width: number;
    } | null>(null);

    function startColumnResize(columnName: string, event: PointerEvent<HTMLDivElement>) {
        if (event.button !== 0) {
            return;
        }

        const header = event.currentTarget.parentElement;

        if (header === null) {
            return;
        }

        event.currentTarget.setPointerCapture(event.pointerId);
        columnDrag.current = {
            columnName,
            pointerX: event.clientX,
            width: header.getBoundingClientRect().width,
        };
    }

    function resizeColumn(event: PointerEvent<HTMLDivElement>) {
        const drag = columnDrag.current;

        if (drag === null) {
            return;
        }

        const width = Math.max(MIN_COLUMN_WIDTH, Math.round(drag.width + event.clientX - drag.pointerX));
        setDraftWidths((current) => ({ ...current, [drag.columnName]: width }));
    }

    function endColumnResize() {
        const drag = columnDrag.current;
        columnDrag.current = null;
        const width = drag === null ? undefined : draftWidths[drag.columnName];

        if (drag !== null && width !== undefined) {
            onWidthChange(drag.columnName, width);
        }

        setDraftWidths({});
    }

    const gridTemplateColumns = columns
        .map((column) => {
            const width = columnWidths[column.key];

            return width === undefined ? `minmax(10rem, ${column.grow ?? 1}fr)` : `${width}px`;
        })
        .join(" ");

    function resizer(key: string) {
        return (
            <div
                data-slot="column-resizer"
                onPointerDown={(event) => startColumnResize(key, event)}
                onPointerMove={resizeColumn}
                onPointerUp={endColumnResize}
                onPointerCancel={endColumnResize}
                className="absolute inset-y-0 -right-1 z-10 w-2 cursor-col-resize after:absolute after:inset-y-1 after:left-1/2 after:w-0.5 after:-translate-x-1/2 after:rounded-full hover:after:bg-primary"
            />
        );
    }
    return { gridTemplateColumns, columnWidths, resizer };
}

export function ReportGrid({
    viewportRef,
    headerRef,
    headers,
    children,
    gridTemplateColumns,
    label,
}: {
    viewportRef?: Ref<HTMLDivElement>;
    headerRef?: Ref<HTMLDivElement>;
    headers: ReactNode;
    children: ReactNode;
    gridTemplateColumns: string;
    label?: string;
}) {
    return (
        <ScrollArea.Root className="relative size-full border-y text-sm">
            <ScrollArea.Viewport ref={viewportRef} className="size-full overscroll-contain">
                {/* Inline: Base UI sets an inline min-width of fit-content, which beats a class and leaves whitespace. */}
                <ScrollArea.Content role="table" aria-label={label} className="flex min-h-full w-max flex-col" style={{ minWidth: "100%" }}>
                    <div
                        ref={headerRef}
                        role="row"
                        className="sticky top-0 z-10 grid shrink-0 border-b-2 bg-muted font-semibold"
                        style={{ gridTemplateColumns }}
                    >
                        {headers}
                    </div>
                    {children}
                </ScrollArea.Content>
            </ScrollArea.Viewport>

            {(["vertical", "horizontal"] as const).map((orientation) => (
                <ScrollArea.Scrollbar
                    key={orientation}
                    orientation={orientation}
                    className="z-20 flex p-0.5 opacity-0 transition-opacity duration-150 data-hovering:opacity-100 data-scrolling:opacity-100 data-[orientation=horizontal]:h-2.5 data-[orientation=horizontal]:flex-col data-[orientation=vertical]:w-2.5"
                >
                    <ScrollArea.Thumb className="flex-1 rounded-full bg-foreground/30 hover:bg-foreground/50" />
                </ScrollArea.Scrollbar>
            ))}
        </ScrollArea.Root>
    );
}

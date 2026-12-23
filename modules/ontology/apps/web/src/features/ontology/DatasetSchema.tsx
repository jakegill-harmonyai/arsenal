import type { PipelineDefinition } from "@/api/generated";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { FieldIcon, Modal, title } from "./shared";

type Schema = Pick<PipelineDefinition, "id" | "output" | "measures">;

export function DatasetSchema({ pipeline, close }: { pipeline: Schema; close: () => void }) {
  const { output, measures } = pipeline;
  const hasMeasures = Object.keys(measures).length > 0;
  return (
    <Modal name={title(pipeline.id) + " schema"} close={close}>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Column</TableHead>
            <TableHead>Type</TableHead>
            <TableHead>Constraint</TableHead>
            {hasMeasures && <TableHead>Measure</TableHead>}
          </TableRow>
        </TableHeader>
        <TableBody>
          {Object.entries(output.fields).map(([name, type]) => {
            const primary = output.key.includes(name);
            const measure = measures[name];
            return (
              <TableRow key={name}>
                <TableCell>
                  <span className="flex items-center gap-2">
                    <FieldIcon primary={primary} type={type} />
                    {name}
                  </span>
                </TableCell>
                <TableCell>{type}</TableCell>
                <TableCell>
                  {primary ? "Primary key" : output.nullable?.includes(name) ? "Nullable" : "Required"}
                  {output.time_series?.includes(name) && " · Time series"}
                </TableCell>
                {hasMeasures && (
                  <TableCell className="min-w-44 whitespace-normal">
                    {measure ? (
                      <>
                        {measure.description}
                        <div className="mt-1 text-xs text-muted-foreground">
                          Unit · {measure.unit} &nbsp; Grain · {measure.grain}
                        </div>
                      </>
                    ) : (
                      "—"
                    )}
                  </TableCell>
                )}
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </Modal>
  );
}

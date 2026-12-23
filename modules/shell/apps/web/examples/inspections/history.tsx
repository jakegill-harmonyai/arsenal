import { Plus } from "lucide-react";
import type { ShellContext } from "../../../sdk";
import { Button } from "../../src/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../ui/card";
import { records } from "./storage";

export default function History({ shell }: { shell: ShellContext }) {
	const items = records();
	const record = shell.basePath + "/record";
	return (
		<div className="mx-auto grid max-w-4xl gap-6">
			<div className="flex flex-wrap items-center justify-between gap-4">
				<h1 className="text-2xl font-semibold tracking-tight">Inspection log</h1>
				<Button onClick={() => shell.navigate(record)}>
					<Plus />
					New inspection
				</Button>
			</div>
			<Card>
				<CardHeader>
					<CardTitle>{items.length ? "Saved inspections" : "No inspections yet"}</CardTitle>
					<CardDescription>Example records are saved in this browser.</CardDescription>
				</CardHeader>
				{items.length > 0 && (
					<CardContent className="grid gap-2">
						{items.map((item) => (
							<Button
								className="justify-start"
								key={item.id}
								variant="outline"
								onClick={() => shell.navigate(record + "/" + item.id)}
							>
								{item.asset}
								<span className="truncate font-normal text-muted-foreground">{item.notes}</span>
							</Button>
						))}
					</CardContent>
				)}
			</Card>
		</div>
	);
}

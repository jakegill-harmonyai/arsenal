import { useState } from "react";
import { createRoot } from "react-dom/client";
import { Search } from "lucide-react";
import type { ProductModule } from "../../../sdk";
import { Input } from "../ui/input";
import { Badge } from "../ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../ui/table";
import "./styles.css";

const inventory = [
	["P-101", "Intake pump", "Pump station", "Operating"],
	["P-102", "Standby pump", "Pump station", "Standby"],
	["C-204", "Air compressor", "Utilities", "Operating"],
	["V-305", "Control valve", "Treatment", "In service"],
	["F-603", "Sand filter", "Treatment", "Maintenance"],
];

function Inventory() {
	const [query, setQuery] = useState("");
	const rows = inventory.filter((row) => row.join(" ").toLowerCase().includes(query.trim().toLowerCase()));
	return (
		<div className="mx-auto grid max-w-5xl gap-6">
			<div className="flex flex-wrap items-center justify-between gap-4">
				<div className="flex items-center gap-3">
					<h1 className="text-2xl font-semibold tracking-tight">Equipment</h1>
					<Badge variant="secondary">{rows.length}</Badge>
				</div>
				<div className="relative w-full sm:w-64">
					<Search className="pointer-events-none absolute top-2 left-2.5 size-4 text-muted-foreground" />
					<Input
						type="search"
						aria-label="Search assets"
						className="pl-8"
						value={query}
						onChange={(event) => setQuery(event.target.value)}
						placeholder="Search assets"
					/>
				</div>
			</div>
			<div className="overflow-hidden rounded-lg border">
				<Table>
					<TableHeader>
						<TableRow>
							{["Asset ID", "Name", "Location", "Status"].map((label) => (
								<TableHead key={label} className="px-4">
									{label}
								</TableHead>
							))}
						</TableRow>
					</TableHeader>
					<TableBody>
						{rows.map(([id, name, site, status]) => (
							<TableRow key={id}>
								<TableCell className="px-4 py-3 font-mono text-xs text-muted-foreground">{id}</TableCell>
								<TableCell className="px-4 font-medium">{name}</TableCell>
								<TableCell className="px-4">{site}</TableCell>
								<TableCell className="px-4">
									<Badge variant={status === "Maintenance" ? "secondary" : "outline"}>{status}</Badge>
								</TableCell>
							</TableRow>
						))}
						{!rows.length && (
							<TableRow>
								<TableCell className="h-24 text-center text-muted-foreground" colSpan={4}>
									No matching assets
								</TableCell>
							</TableRow>
						)}
					</TableBody>
				</Table>
			</div>
		</div>
	);
}

export const mount: ProductModule["mount"] = async (container) => {
	const root = createRoot(container);
	root.render(<Inventory />);
	return () => root.unmount();
};

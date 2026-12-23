import { useState } from "react";
import type { ShellContext } from "../../../sdk";
import { Button } from "../../src/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../ui/card";
import { Input } from "../ui/input";
import { records, save } from "./storage";

export default function RecordPage({ shell, url }: { shell: ShellContext; url: URL }) {
	// Keep existing query-string bookmarks working.
	const id = url.pathname.slice((shell.basePath + "/record/").length) || url.searchParams.get("id");
	const saved = records().find((item) => item.id === id);
	const [asset, setAsset] = useState(saved?.asset ?? "");
	const [notes, setNotes] = useState(saved?.notes ?? "");
	const [message, setMessage] = useState("");
	if (id && !saved)
		return (
			<p role="alert" className="p-6">
				Inspection not found in this browser.
			</p>
		);
	return (
		<div className="mx-auto max-w-xl p-6">
			<Card>
				<CardHeader>
					<CardTitle>
						<h1>{id ? "Edit inspection" : "New inspection"}</h1>
					</CardTitle>
				</CardHeader>
				<CardContent>
					<form
						className="grid gap-5"
						onChange={() => {
							shell.setDirty(true);
							setMessage("");
						}}
						onSubmit={(event) => {
							event.preventDefault();
							const key = id ?? crypto.randomUUID();
							save({ id: key, asset, notes });
							shell.setDirty(false);
							setMessage("Inspection saved");
							if (!id) shell.navigate(shell.basePath + "/record/" + key, { replace: true });
						}}
					>
						<label className="grid gap-2 font-medium">
							Asset ID
							<Input required value={asset} onChange={(event) => setAsset(event.target.value)} placeholder="P-101" />
						</label>
						<label className="grid gap-2 font-medium">
							Observations
							<Input required value={notes} onChange={(event) => setNotes(event.target.value)} />
						</label>
						<div className="flex items-center gap-2">
							<Button type="submit">Save inspection</Button>
							<Button type="button" variant="outline" onClick={() => shell.navigate(shell.basePath)}>
								Close
							</Button>
						</div>
						{message && (
							<p role="status" className="text-muted-foreground">
								{message}
							</p>
						)}
					</form>
				</CardContent>
			</Card>
		</div>
	);
}

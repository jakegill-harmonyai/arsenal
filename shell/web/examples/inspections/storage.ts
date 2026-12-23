export interface Inspection {
	id: string;
	asset: string;
	notes: string;
}

const key = "shell-example.inspections";

export function records(): Inspection[] {
	return JSON.parse(localStorage.getItem(key) ?? "[]");
}

export function save(inspection: Inspection) {
	localStorage.setItem(key, JSON.stringify([inspection, ...records().filter((item) => item.id !== inspection.id)]));
}

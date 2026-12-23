import { lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import type { ProductModule } from "../../../sdk";
import { Spinner } from "../../src/components/ui/spinner";
import "./styles.css";

const History = lazy(() => import("./history"));
const RecordPage = lazy(() => import("./record"));

export const mount: ProductModule["mount"] = async (container, shell) => {
	const root = createRoot(container);
	function render(url: URL) {
		const Page = url.pathname === shell.basePath ? History : RecordPage;
		root.render(
			<Suspense fallback={<Spinner />}>
				<Page shell={shell} url={url} />
			</Suspense>,
		);
	}
	render(shell.location);
	const unsubscribe = shell.onLocationChange(render);
	return () => {
		unsubscribe();
		root.unmount();
	};
};

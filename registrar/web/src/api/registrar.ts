import { createContext, useContext } from "react";
import type {
  ApplicationRead,
  ApplicationCreate,
  ApplicationUpdate,
  ContractRead,
  ContractWrite,
  InputEvaluation,
  PreviewRequest,
  Preview,
  PublishedResource,
} from "./generated";

export function createRegistrar(base: string, lifetime?: AbortSignal) {
  async function request<T>(
    path: string,
    method = "GET",
    body?: unknown,
  ): Promise<T> {
    const response = await fetch(base + "/registrar" + path, {
      method,
      signal: lifetime,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    const value = await response.json().catch(() => {
      throw new Error("Registrar returned an unexpected response.");
    });
    if (!response.ok) {
      const detail = value?.detail;
      if (Array.isArray(detail))
        throw new Error(
          detail.map((e) => [e.loc?.at(-1), e.msg].join(" ")).join(". "),
        );
      throw new Error(
        typeof detail === "string"
          ? detail
          : "Request failed (" + response.status + ")",
      );
    }
    return value;
  }
  return {
    applications: () => request<ApplicationRead[]>("/applications"),
    create: (body: ApplicationCreate) =>
      request<ApplicationRead>("/applications", "POST", body),
    update: (id: string, body: ApplicationUpdate) =>
      request<ApplicationRead>("/applications/" + id, "PUT", body),
    contracts: () => request<ContractRead[]>("/contracts"),
    contract: (id: string) =>
      request<ContractRead | null>("/applications/" + id + "/contract"),
    save: (id: string, body: ContractWrite) =>
      request<ContractRead>("/applications/" + id + "/contract", "PUT", body),
    evaluate: (body: ContractWrite) =>
      request<InputEvaluation>("/contracts/evaluate", "POST", body),
    resources: () => request<PublishedResource[]>("/resources"),
    preview: (body: PreviewRequest) =>
      request<Preview>("/resources/preview", "POST", body),
  };
}

export const RegistrarContext = createContext(createRegistrar("/api"));
export const useRegistrar = () => useContext(RegistrarContext);

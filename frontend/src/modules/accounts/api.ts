import { request, requestBlob, type RequestOptions } from "@/shared/request";
import { setSessionStatus } from "@/shared/stores/session";
import type * as T from "./types";

/** GET /api/v1/setup/status */
export function getSetupStatus(
  options: RequestOptions = {},
): Promise<T.GetSetupStatusResult> {
  return request<T.GetSetupStatusResult>(`/setup/status`, {
    ...options,
    method: "GET",
  });
}

/** POST /api/v1/setup */
export function createSetupAccount(
  input: T.CreateSetupAccountInput,
  options: RequestOptions = {},
): Promise<T.CreateSetupAccountResult> {
  return request<T.CreateSetupAccountResult>(`/setup`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  }).then((account) => {
    setSessionStatus("authenticated");
    return account;
  });
}

/** POST /api/v1/setup/complete */
export function completeSetup(
  input: T.CompleteSetupInput = {},
  options: RequestOptions = {},
): Promise<T.CompleteSetupResult> {
  return request<T.CompleteSetupResult>(`/setup/complete`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** POST /api/v1/auth/login */
export function login(
  input: T.LoginInput,
  options: RequestOptions = {},
): Promise<T.LoginResult> {
  return request<T.LoginResult>(`/auth/login`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  }).then((account) => {
    setSessionStatus("authenticated");
    return account;
  });
}

/** POST /api/v1/auth/register */
export function registerAccount(
  options: RequestOptions = {},
): Promise<T.RegisterAccountResult> {
  return request<T.RegisterAccountResult>(`/auth/register`, {
    ...options,
    method: "POST",
  });
}

/** POST /api/v1/auth/refresh */
export function refreshSession(
  options: RequestOptions = {},
): Promise<T.RefreshSessionResult> {
  return request<T.RefreshSessionResult>(`/auth/refresh`, {
    ...options,
    method: "POST",
  });
}

/** POST /api/v1/auth/logout */
export function logout(options: RequestOptions = {}): Promise<T.LogoutResult> {
  return request<T.LogoutResult>(`/auth/logout`, {
    ...options,
    method: "POST",
  }).then((result) => {
    setSessionStatus("anonymous");
    return result;
  });
}

/** GET /api/v1/me */
export function getMe(options: RequestOptions = {}): Promise<T.GetMeResult> {
  return request<T.GetMeResult>(`/me`, { ...options, method: "GET" }).then(
    (account) => {
      setSessionStatus("authenticated");
      return account;
    },
  );
}

/** DELETE /api/v1/me */
export function deleteAccount(
  input: T.DeleteAccountInput,
  options: RequestOptions = {},
): Promise<T.DeleteAccountResult> {
  return request<T.DeleteAccountResult>(`/me`, {
    ...options,
    method: "DELETE",
    body: JSON.stringify(input),
  });
}

/** PATCH /api/v1/me */
export function updateMe(
  input: T.UpdateMeInput,
  options: RequestOptions = {},
): Promise<T.UpdateMeResult> {
  return request<T.UpdateMeResult>(`/me`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(input),
  });
}

/** POST /api/v1/me/password */
export function changePassword(
  input: T.ChangePasswordInput,
  options: RequestOptions = {},
): Promise<T.ChangePasswordResult> {
  return request<T.ChangePasswordResult>(`/me/password`, {
    ...options,
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** DELETE /api/v1/me/data */
export function clearPersonalData(
  input: T.ClearPersonalDataInput,
  options: RequestOptions = {},
): Promise<T.ClearPersonalDataResult> {
  return request<T.ClearPersonalDataResult>(`/me/data`, {
    ...options,
    method: "DELETE",
    body: JSON.stringify(input),
  });
}

/** GET /api/v1/me/export */
export function getExport(
  options: RequestOptions = {},
): Promise<T.GetExportResult> {
  return request<T.GetExportResult>(`/me/export`, {
    ...options,
    method: "GET",
  });
}

/** POST /api/v1/me/export */
export function createExport(
  options: RequestOptions = {},
): Promise<T.CreateExportResult> {
  return request<T.CreateExportResult>(`/me/export`, {
    ...options,
    method: "POST",
  });
}

/** GET /api/v1/me/export/{export_id}/download */
export function downloadExport(
  export_id: string,
  options: RequestOptions = {},
): Promise<T.DownloadExportResult> {
  return requestBlob(`/me/export/${encodeURIComponent(export_id)}/download`, {
    ...options,
    method: "GET",
  });
}

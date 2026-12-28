import { apiRequest } from './client';
import type {
  DashboardPayload,
  OlapSceneQuery,
  OlapScenesResponse,
  OverviewFilterOptions,
} from './types';

export const overviewApi = {
  getDashboard: (datasetId?: string) =>
    apiRequest<DashboardPayload>(
      `/overview/dashboard${datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ''}`
    ),

  getFilters: (datasetId?: string) =>
    apiRequest<OverviewFilterOptions>(
      `/overview/filters${datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ''}`
    ),

  queryScenes: (payload: OlapSceneQuery) =>
    apiRequest<OlapScenesResponse>('/overview/scenes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};

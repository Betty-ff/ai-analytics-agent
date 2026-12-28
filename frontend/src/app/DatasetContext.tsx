import * as React from 'react';
import { useQuery } from '@tanstack/react-query';
import { datasetsApi, queryKeys, type DatasetItem } from '@/api';
import { useAuth } from './AuthContext';

const ACTIVE_DATASET_KEY = 'analytics_active_dataset_id';

interface DatasetContextValue {
  datasets: DatasetItem[];
  activeDatasetId: string;
  activeDataset: DatasetItem | null;
  setActiveDatasetId: (id: string) => void;
  isLoading: boolean;
  refetchDatasets: () => Promise<void>;
}

const DatasetContext = React.createContext<DatasetContextValue | null>(null);

export function DatasetProvider({ children }: { children: React.ReactNode }) {
  const { isAuthenticated, defaultDatasetId } = useAuth();
  const [activeDatasetId, setActiveDatasetIdState] = React.useState<string>(() => {
    try {
      return localStorage.getItem(ACTIVE_DATASET_KEY) || '';
    } catch {
      return '';
    }
  });

  const { data, isLoading, refetch } = useQuery({
    queryKey: queryKeys.datasets.all,
    queryFn: async () => (await datasetsApi.list()).datasets,
    enabled: isAuthenticated,
    staleTime: 30_000,
  });

  const datasets = React.useMemo(() => data ?? [], [data]);

  const setActiveDatasetId = React.useCallback((id: string) => {
    setActiveDatasetIdState(id);
    try {
      if (id) {
        localStorage.setItem(ACTIVE_DATASET_KEY, id);
      } else {
        localStorage.removeItem(ACTIVE_DATASET_KEY);
      }
    } catch {
      /* ignore */
    }
  }, []);

  // Reconcile active dataset when list or default changes
  React.useEffect(() => {
    if (!isAuthenticated) {
      setActiveDatasetIdState('');
      return;
    }
    if (datasets.length === 0) {
      if (!activeDatasetId && defaultDatasetId) {
        setActiveDatasetId(defaultDatasetId);
      }
      return;
    }
    const existing = datasets.find((d) => d.id === activeDatasetId);
    if (existing) return;

    const preferred =
      datasets.find((d) => d.id === defaultDatasetId && d.status === 'ready') ||
      datasets.find((d) => d.status === 'ready') ||
      datasets[0];
    if (preferred) {
      setActiveDatasetId(preferred.id);
    }
  }, [isAuthenticated, datasets, activeDatasetId, defaultDatasetId, setActiveDatasetId]);

  const activeDataset = React.useMemo(
    () => datasets.find((d) => d.id === activeDatasetId) ?? null,
    [datasets, activeDatasetId]
  );

  const refetchDatasets = React.useCallback(async () => {
    await refetch();
  }, [refetch]);

  const value = React.useMemo<DatasetContextValue>(
    () => ({
      datasets,
      activeDatasetId,
      activeDataset,
      setActiveDatasetId,
      isLoading,
      refetchDatasets,
    }),
    [datasets, activeDatasetId, activeDataset, setActiveDatasetId, isLoading, refetchDatasets]
  );

  return <DatasetContext.Provider value={value}>{children}</DatasetContext.Provider>;
}

export function useDataset(): DatasetContextValue {
  const ctx = React.useContext(DatasetContext);
  if (!ctx) throw new Error('useDataset must be used inside DatasetProvider');
  return ctx;
}

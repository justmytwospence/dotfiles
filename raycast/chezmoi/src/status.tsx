import { useManagedIndex, useStatus } from "./hooks.ts";
import { StatusList } from "./components/StatusList.tsx";

export default function Command() {
  const { data, isLoading, error, revalidate } = useStatus();
  const managed = useManagedIndex();
  return <StatusList entries={data} managed={managed} isLoading={isLoading} error={error} onRefresh={revalidate} />;
}

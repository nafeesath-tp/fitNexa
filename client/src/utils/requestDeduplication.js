const pendingRequests = new Map();

export const deduplicateRequest = (key, requestFn) => {
    if (pendingRequests.has(key)) {
        return pendingRequests.get(key);
    }

    const requestPromise = requestFn()
        .finally(() => {
            pendingRequests.delete(key);
        });

    pendingRequests.set(key, requestPromise);

    return requestPromise;
};
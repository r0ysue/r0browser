using Xunit;

// The tests of this assembly change environment variables (the kernels root, the
// api key, the fingerprint file), so they must not run next to each other.
[assembly: CollectionBehavior(DisableTestParallelization = true)]

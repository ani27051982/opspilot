<!-- Author: Animesh Kumar Dubey -->

# Test strategy

The Python unit suite runs with an 80% line-coverage threshold. Java tests run through Maven `verify`. The React UI runs component tests and a production TypeScript build. GitHub Actions builds all three containers. Integration suites for PostgreSQL, Redis, identity, event streaming, and cloud deployment are added with their corresponding service implementations.

// The base of every per-area API client: it holds the shared HttpClient its calls go through.
export class ApiArea {
    constructor(http) {
        this.http = http;
    }
}

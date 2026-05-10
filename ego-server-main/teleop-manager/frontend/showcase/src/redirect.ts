/**
 * ego.verlet.co → data.verlet.co redirect worker
 *
 * Preserves the full path and query string.
 */
export default {
	async fetch(request: Request): Promise<Response> {
		const url = new URL(request.url);
		url.hostname = "data.verlet.co";
		return Response.redirect(url.toString(), 301);
	},
};

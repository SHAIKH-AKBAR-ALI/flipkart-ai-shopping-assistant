const backend = process.env.BACKEND_PUBLIC_URL;
let origin;
if (backend) {
  const target = new URL(backend);
  if (target.protocol !== 'https:' || target.href !== target.origin + '/') {
    throw new Error('BACKEND_PUBLIC_URL must be an HTTPS origin without a path or credentials.');
  }
  origin = target.origin;
}

export const config = {
  framework: 'astro',
  rewrites: origin ? [{ source: '/api/:path*', destination: origin + '/:path*' }] : [],
};
